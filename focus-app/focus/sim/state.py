"""Keyed synthetic source replica, read through the same fixture capture and admission as FOCUS."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.clock import FixedClock
from focus.codec import _Rows, canonical_bytes, canonical_chunks, strict_loads
from focus.data.acquisition import (
    AcquireRequest,
    Dependencies,
    begin_or_replay,
    capture_all,
    run_rejection,
)
from focus.data.datasets import FixtureDatasetReader
from focus.data.fixture_store import FixtureStore
from focus.data.incumbent_store import head_references
from focus.data.registry import REGISTRY
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import TimezonePolicy
from focus.sim.traits import stream


def stamp(instant):
    return instant.isoformat().replace("+00:00", "Z")


def _key(spec, row):
    # Some registry keys group several source records by person.
    if spec.name == "scope_receipt":
        return canonical_bytes(row["LINE_NUMBER"])
    columns = spec.key_columns + (("CERT_CODE",) if spec.name == "mechanic_certs" else ())
    return canonical_bytes(tuple(row[col] for col in columns))


class Replica:
    """SQLite owns the latest captured facts. Only refresh business rows that changed."""

    def __init__(self, con, fixture, zone):
        self.con = con
        self.fixture = fixture
        self.zone = ZoneInfo(zone)
        self.started = False
        self.release_day = fixture.cut_date if fixture.spec.release_lead_days is not None else None
        self.release_counts = {}
        self.kit_dates = {}
        self.arrived_kits = set()
        self.pending = []
        self.removals = []
        self.tally = {}
        self.roster = tuple(fixture.iter_rows("shift_roster"))
        self.leave = set()
        for name in fixture.datasets:
            if name not in REGISTRY:
                raise ValueError("UNKNOWN_SIMULATION_SOURCE")
            con.execute(f"CREATE TABLE src_{name}(key BLOB PRIMARY KEY, payload BLOB NOT NULL)")

    def local(self, instant):
        return instant.astimezone(self.zone).replace(tzinfo=None).isoformat()

    def _put(self, name, rows):
        spec = REGISTRY[name]
        cursor = self.con.executemany(
            f"""INSERT INTO src_{name}(key,payload) VALUES (?,?)
            ON CONFLICT(key) DO UPDATE SET payload=excluded.payload WHERE payload<>excluded.payload""",
            ((_key(spec, row), canonical_bytes(row)) for row in rows),
        )
        self.tally[name][0] += cursor.rowcount

    def upsert(self, effective_at, name, row):
        self.pending.append((effective_at, name, row))

    def remove(self, effective_at, name, row):
        self.removals.append((effective_at, name, _key(REGISTRY[name], row), self._kit(name, row)))

    def _kit(self, name, row):
        if (
            self.release_day is not None
            and name == "etracs_active"
            and row.get("REASON_CODE") == "LATE_KIT"
        ):
            return row["ITEM_NUMBER"]
        return None

    def get(self, name, **fields):
        item = self.con.execute(
            f"SELECT payload FROM src_{name} WHERE key=?", (_key(REGISTRY[name], fields),)
        ).fetchone()
        return strict_loads(item[0]) if item else None

    def rows(self, name):
        if name not in REGISTRY:
            raise ValueError("UNKNOWN_SIMULATION_SOURCE")
        for (payload,) in self.con.execute(f"SELECT payload FROM src_{name} ORDER BY rowid"):
            yield strict_loads(payload)

    def _attendance(self, shift, cut, seed, floor):
        # Pre-shift visibility is limited to scheduled leave. Late absence belongs to execution.
        day = shift.start_date.isoformat()
        self.leave.clear()
        self.tally["availability_exceptions"][1] += self.con.execute(
            "DELETE FROM src_availability_exceptions"
        ).rowcount
        for row in self.roster:
            person = row["PERSON_KEY"]
            if stream(seed, "leave", person, day).random() < floor.planned_absence:
                self.leave.add(person)
                key = f"{person}-{day}"
                self._put(
                    "availability_exceptions",
                    [
                        {
                            "PERSON_KEY": person,
                            "PRODUCTION_DAY": day,
                            "SHIFT_NUMBER": row["SHIFT_NUMBER"],
                            "KIND": "LEAVE",
                            "START_LOCAL": None,
                            "END_LOCAL": None,
                            "OBSERVED_AT_UTC": stamp(cut),
                            "EVIDENCE_REF": key,
                            "EXCEPTION_KEY": key,
                            "SOURCE_REVISION": "1",
                            "LOCAL_TIME_ZONE": self.zone.key,
                            "IS_VOIDED": False,
                        }
                    ],
                )

    def _release(self, day):
        """Insert only first appearances. Timed floor updates retain priority over the feed."""
        for name, row in self.fixture.iter_arrivals(self.release_day, day):
            # One shared SKU, one observed disposition, even for a user of the
            # kit whose job did not exist when the slip or receipt was recorded.
            if kit := self._kit(name, row):
                if kit in self.arrived_kits:
                    continue
                if kit in self.kit_dates:
                    row["ETRAC_ECD"] = self.kit_dates[kit]
            spec = REGISTRY[name]
            added = self.con.execute(
                f"INSERT INTO src_{name}(key,payload) VALUES (?,?) ON CONFLICT(key) DO NOTHING",
                (_key(spec, row), canonical_bytes(row)),
            ).rowcount
            self.tally[name][0] += added
            if name == "master_task_list" and added:
                self.release_counts["released_rework" if row["IS_REWORK"] else "released_baseline"] += 1
        self.release_day = day

    def pull(self, shift, cut, seed, floor):
        self.tally = {name: [0, 0] for name in self.fixture.datasets}
        if self.release_day is not None:
            day = cut.astimezone(self.zone).date()
            if day < self.release_day:
                raise ValueError("INVALID_RELEASE_WINDOW")
            self.release_counts = {"released_baseline": 0, "released_rework": 0}
        if not self.started:
            for name in self.fixture.datasets:
                if name != "attendance_shift":
                    self._put(name, self.fixture.iter_rows(name))
            self.started = True
            if self.release_day is not None:
                # Each initial repair has exactly one matching graph row.
                repairs = self.tally["neo_graph_rework"][0]
                self.release_counts["released_rework"] = repairs
                self.release_counts["released_baseline"] = self.tally["master_task_list"][0] - repairs
        if shift.number == 1:
            self._attendance(shift, cut, seed, floor)
        for instant, name, row in sorted(self.pending, key=lambda e: e[0]):
            if instant <= cut:
                self._put(name, [row])
                if kit := self._kit(name, row):
                    self.kit_dates[kit] = row["ETRAC_ECD"]
        self.pending = [e for e in self.pending if e[0] > cut]
        for instant, name, key, kit in self.removals:
            if instant <= cut:
                if kit:
                    self.arrived_kits.add(kit)
                self.tally[name][1] += self.con.execute(
                    f"DELETE FROM src_{name} WHERE key=?", (key,)
                ).rowcount
        self.removals = [e for e in self.removals if e[0] > cut]
        if self.release_day is not None and day != self.release_day:
            self._release(day)
        self.con.executemany(
            "INSERT INTO method_source VALUES (?,?,?,?)",
            ((shift.id, k, *v) for k, v in self.tally.items()),
        )
        return tuple(map(sum, zip(*self.tally.values())))

    def _fresh_rows(self, name, cut, *, empty_wip=False):
        spec = REGISTRY[name]
        refresh = self.local(cut - timedelta(minutes=5))
        # Count the actual source once while streaming. Completed lines remain
        # in source totals even when excluded from the active WIP census.
        census = self.release_day is not None and name == "master_task_list"
        count = repairs = opened = 0
        for row in self.rows(name):
            if census:
                count += 1
                repairs += row["IS_REWORK"]
                opened += row["SHOP_ORDER_STATUS"] != "COMPLETE"
                if empty_wip:
                    continue
            if spec.layer == "SOURCE" and spec.row_clock_column and not spec.cutoff_column:
                row[spec.row_clock_column] = refresh
            yield row
        if census:
            self.release_counts.update(
                source_jobs=count,
                source_baseline=count - repairs,
                source_rework=repairs,
                source_open=opened,
            )

    def write(self, directory, cut):
        directory.mkdir(parents=True)
        for name in self.fixture.datasets:
            receipt = self.fixture.receipt(name)
            receipt["captured_at_utc"] = stamp(cut)
            if "covered_through_utc" in receipt:
                receipt["covered_through_utc"] = stamp(cut)
            receipt["certified_empty"] = not self.con.execute(
                f"SELECT 1 FROM src_{name} LIMIT 1"
            ).fetchone()
            if self.release_day is not None and name == "master_task_list":
                # The master query selects whole lines with at least one open
                # order. All completed is a valid gap between two releases.
                receipt["certified_empty"] = not any(
                    row["SHOP_ORDER_STATUS"] != "COMPLETE" for row in self.rows(name)
                )
            document = {
                "columns": self.fixture.columns(name),
                "receipt": receipt,
                "rows": _Rows(self._fresh_rows(name, cut, empty_wip=receipt["certified_empty"])),
            }
            with (directory / f"{name}.json").open("wb") as out:
                out.writelines(canonical_chunks(document))


def snapshot_at(replica, services, cut, identity):
    """A separate bounded capture journal per shift, no operational publication or live connections."""
    cfg = services.settings
    policies = services.policies
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        replica.write(root / "fixtures/inputs/simulation", cut)
        store = FixtureStore(root / "journal")
        clock = FixedClock(cut)
        sources = Sources(store, clock=clock)
        deps = Dependencies(replace(cfg, app_root=root), policies, sources, Snapshots(store))
        request = AcquireRequest("fixture", cfg.scope_key, cut, identity, scenario="simulation")
        handle = begin_or_replay(request, cut, sources, deps=deps)
        zone = site_timezone(policies.planning)
        handle.tz = TimezonePolicy.from_settings(cfg.source_timezone_map_json, zone, zone)
        reader = FixtureDatasetReader(clock=clock, site_zone=zone, scope_key=cfg.scope_key)
        captures = capture_all(handle, reader, REGISTRY, None, handle.tz)
        if problem := run_rejection(handle, captures, None):
            raise ValueError((problem.code, problem.detail))
        ctx = AdmissionContext(
            handle.run,
            captures,
            policies.planning,
            policies,
            cfg,
            handle.tz,
            cut,
            handle.run.mode,
            incumbent_references=head_references(services.repositories.plans.store, cfg.scope_key),
        )
        admission = admit(ctx)
        if not admission.reconciliation.ok:
            raise ValueError("SIMULATION_CENSUS_NOT_RECONCILED")
        return build_snapshot(admission)
