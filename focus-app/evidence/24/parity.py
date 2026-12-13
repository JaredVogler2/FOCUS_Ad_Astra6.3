"""Compare actual weekly ratings from the two independent read paths, including a correction.

Run via bash evidence/24/seed.sh --empty -- python -m evidence.24.parity
Only aggregate, non-personal evidence is emitted. Do not use on a live connection.
"""

import json
import os
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from uuid import uuid4

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.data.gridiron_inputs import FixtureInputs, SqlInputs
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence
from focus.gridiron.identity import identity_token
from focus.gridiron.league import build_setup, is_due
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import latest_priors, rate_week
from focus.gridiron.roster import active_in, effective_decision
from focus.gridiron.serializers import decode_rating
from focus.runtime import build_services
from tools.build_gridiron_demo import FIXTURE, Demo, _check
from tools.gridiron_seed import _Bound, disposable_settings, seed_disposable

KEY = b"TEST-GRIDIRON-IDENTITY"


@contextmanager
def worker(store):
    cur = store.cur
    name = "parity_" + uuid4().hex
    cur.execute(
        f"CREATE USER [{name}] WITHOUT LOGIN; ALTER ROLE focus_gridiron_worker ADD MEMBER [{name}]"
    )
    cur.execute(f"EXECUTE AS USER = '{name}'")
    try:
        cur.execute(
            "SELECT IS_ROLEMEMBER('focus_gridiron_worker'),IS_MEMBER('db_owner'),HAS_PERMS_BY_NAME('focus.TeamShiftPerformance','OBJECT','SELECT')"
        )
        row = cur.fetchone()
        if row[:2] != (1, 0) or row[2]:
            raise SqlError("GRIDIRON_ROLE_REQUIRED")
        yield store
    finally:
        cur.execute("REVERT")
        cur.execute(f"DROP USER [{name}]")


class History(SqlInputs):
    """Hold only verified opt-ins in memory at each successive accepted SQL plan head."""

    def __init__(self, scope, store, proofs):
        super().__init__(scope, store)
        self.proofs = proofs

    def team_authority(self, scope, week=None):
        self._scope(scope)
        yield from self.proofs[week]


def compare(cfg, setup, policy, grading, left, right, *, first=1, last=8, previous=None):
    a, b = previous or ([], [])
    codes = {f.id: f.code for f in setup.franchises}
    reports = []
    for w in setup.weeks[first - 1 : last]:
        for source, runs in ((left, a), (right, b)):
            repo = EvidenceReader(
                source, cfg, grading, setup.franchises, setup.players, setup.enrollments, setup.roster
            )
            mark = source.evaluate_watermark(cfg.scope_key)
            assert is_due(w, mark, mark, len(runs) >= w.number - 1, policy) is None
            revision = 1 if previous is None else 2
            ev = collect_week_evidence(
                repo, setup.league, setup.season, w, policy, identity_key=KEY, revision=revision
            )
            options = (
                {}
                if revision == 1
                else {
                    "revision": revision,
                    "supersedes": runs[w.number - 1].id,
                    "reason": "LATE_CORRECTION",
                }
            )
            result = rate_week(ev, latest_priors(runs[: w.number - 1]), policy, **options)
            assert result.outcome == "FROZEN", result.reason
            assert decode_rating(canonical_bytes(result)) == result
            if revision == 2:
                assert result.inputs_sha != runs[w.number - 1].inputs_sha
                runs[w.number - 1] = result
            else:
                runs.append(result)
        file, sql = a[w.number - 1], b[w.number - 1]
        equal = file == sql and canonical_bytes(file) == canonical_bytes(sql)
        if w.number < 7:
            assert equal, (
                w.number,
                [x.code for x, y in zip(file.feeds, sql.feeds, strict=True) if x != y],
            )

        def changed(first, second):
            return [codes[x.franchise_id] for x, y in zip(first, second, strict=True) if x != y]

        delta = changed(file.franchises, sql.franchises)
        assert set(delta) <= ({"STL"} if w.number >= 7 else set())
        if w.number == 7:
            assert delta == ["STL"]
            assert any(
                codes[t.franchise_id] == "STL" and t.reasons == ("RECONCILIATION_FAILED:R1",)
                for t in file.franchises
            )
            assert all(t.status == "READY" for t in sql.franchises)
        for field in ("players", "fits", "measures", "proofs"):

            def relevant(run, field=field):
                ids = {r.franchise_id for r in run.franchises if codes[r.franchise_id] != "STL"}
                ids.update(p.player_id for p in run.players if p.franchise_id in ids)
                subject = {
                    "players": "player_id",
                    "fits": "player_id",
                    "measures": "subject_id",
                    "proofs": "franchise_id",
                }[field]
                return [x for x in getattr(run, field) if getattr(x, subject) in ids]

            assert relevant(file) == relevant(sql), (w.number, field)
        reports.append(
            {
                "week": w.number,
                "revision": sql.revision,
                "identical_full_run": equal,
                "different_franchises": delta,
                "fixture_sha": content_sha256(file),
                "sql_sha": content_sha256(sql),
                "players": len(sql.players),
                "measures": len(sql.measures),
                "proofs": len(sql.proofs),
            }
        )
    return reports, (a, b)


def main():
    if os.getenv("FOCUS_GRIDIRON_SEED_STAGE") != "empty" or not __debug__:
        raise ValueError("DISPOSABLE_REPLICA_REQUIRED")
    sqlcfg = disposable_settings()
    admin = SqlStore(SqlConnectionFactory(sqlcfg))
    with TemporaryDirectory() as temp:
        cfg = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": temp})
        scope = cfg.scope_key
        services = build_services(cfg)
        policy = GridironPolicy.from_policy(services.policies.gridiron)
        spec = strict_loads((FIXTURE / "demo_league.json").read_bytes())
        demo = Demo(spec, spec["generator"]["seed"], True)
        expected = demo.generate()
        directory = FIXTURE / "demo_history"
        assert _check(directory, expected)
        fixture = FixtureInputs.from_directory(scope, directory)
        setup = build_setup(spec, cfg, policy, identity_key=KEY, authorities=fixture)
        proofs = {}

        def remember(n, store):
            roster = {r.player_id for r in setup.roster if active_in(r, setup.season.id, n)}
            allowed = {
                p.token
                for p in setup.players
                if p.token is not None
                and p.id in roster
                and effective_decision(
                    [e for e in setup.enrollments if e.player_id == p.id], setup.weeks[n - 1].cutoff_utc
                )
                == "OPT_IN"
            }
            with worker(store):
                source = SqlInputs(scope, store)
                proofs[n] = tuple(
                    r
                    for r in source.team_authority(scope, n)
                    if identity_token(KEY, scope, r.person_id) in allowed
                )
                assert len(proofs[n]) == len(allowed)

        seed_disposable(demo, expected, corrected=False, on_plan=remember)
        assert len(proofs) == len(setup.weeks)
        with admin.transaction() as cur, worker(_Bound(admin, cur)) as store:
            reports, prior = compare(
                cfg, setup, policy, services.policies.grading, fixture, History(scope, store, proofs)
            )
        seed_disposable(demo, expected, corrected=True)
        fixture = FixtureInputs.from_directory(scope, directory, corrected=True)
        with admin.transaction() as cur, worker(_Bound(admin, cur)) as store:
            revision, _ = compare(
                cfg,
                setup,
                policy,
                services.policies.grading,
                fixture,
                History(scope, store, proofs),
                first=8,
                last=8,
                previous=prior,
            )
        print(
            "S24PARITY",
            json.dumps(
                {
                    "mode": "synthetic",
                    "reader": "focus_gridiron_worker",
                    "sql_authority_captures": len(proofs),
                    "runs": reports + revision,
                },
                sort_keys=True,
            ),
        )


if __name__ == "__main__":
    main()
