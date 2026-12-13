"""Atomic, evaluator-only recognition batches and scoped, consistent team reads.

The evaluator establishes that work earned its award. Storage binds references
to their scope and team, enforces revision chains, and checks SQL display copies.
"""

from base64 import b64decode
from collections import defaultdict
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from fractions import Fraction
from typing import NamedTuple

from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.contracts.evaluation import BadgeAward, RecognitionEvent
from focus.data.history_store import _stamp, _text
from focus.data.performance_store import _exact
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.money import display_decimal


class Appended(NamedTuple):
    events: int
    badges: int


class Snapshot(NamedTuple):
    events: tuple[RecognitionEvent, ...]
    badges: tuple[BadgeAward, ...]
    xp: dict[str, Fraction]

    @property
    def version(self):
        """An append-only stream's cardinalities identify its full, unfiltered head."""
        return len(self.events), len(self.badges)


_EVENT_COLUMNS = (
    "RecognitionEventId,ScopeKey,DedupeKey,BaseKey,EventType,Team,GoalId,ValueDisplay,"
    "Revision,SupersedesRecognitionEventId,PolicyId,CreatedAtUtc"
)
_BADGE_COLUMNS = (
    "BadgeAwardId,ScopeKey,DedupeKey,Badge,Team,Period,Revision,Revoked,"
    "SupersedesBadgeAwardId,AwardedAtUtc"
)
_META = {
    "events": ("RecognitionEvent", _EVENT_COLUMNS, RecognitionEvent),
    "badges": ("BadgeAward", _BADGE_COLUMNS, BadgeAward),
}
_MISSING = "AWARD_EVIDENCE_MISSING"
_CONFLICT = "REVISION_CONTENT_CONFLICT"


def _require(ok, code=_MISSING):
    if not ok:
        raise SqlError(code)


def _project(row):
    if isinstance(row, RecognitionEvent):
        return (
            row.recognition_event_id,
            row.scope_key,
            row.dedupe_key,
            row.base_key,
            row.event_type,
            row.team,
            row.goal_id,
            display_decimal(row.value),
            row.revision,
            row.supersedes,
            row.policy_id,
            _stamp(row.created_at_utc),
        )
    return (
        row.badge_award_id,
        row.scope_key,
        row.dedupe_key,
        row.badge,
        row.team,
        row.period,
        row.revision,
        row.revoked,
        row.supersedes,
        _stamp(row.awarded_at_utc),
    )


def _filter(scope, teams):
    where, args = _exact("ScopeKey", scope)
    if teams is not None:
        where += (
            " AND EXISTS(SELECT 1 FROM OPENJSON(%s) t WHERE t.value=Team "
            "AND CONVERT(varbinary(160),t.value)=CONVERT(varbinary(160),Team))"
        )
        args += (canonical_bytes(sorted(teams)).decode(),)
    return where, args


def _sort_key(record):
    if isinstance(record, RecognitionEvent):
        return record.created_at_utc, record.dedupe_key
    return record.awarded_at_utc, record.dedupe_key


def _items(store, tx, scope, area, *, teams=None, ids=None):
    name, columns, cls = _META[area]
    if ids is not None and not ids:
        return
    if not isinstance(store, SqlStore):
        records = tx.get(area, {})
        keys = records if ids is None else ids.intersection(records)
        for identity in keys:
            body = records[identity]
            if teams is not None and body["team"] not in teams:
                continue
            record = decode_canonical(canonical_bytes(body), cls)
            _require(record.scope_key == scope and _project(record)[0] == identity, _CONFLICT)
            yield record
        return
    table = store.resolve("focus." + name)
    where, args = _filter(scope, teams)
    if ids is not None:
        where += f" AND {name}Id IN (SELECT value FROM OPENJSON(%s))"
        args += (canonical_bytes(sorted(ids)).decode(),)
    fields, clock = columns.rsplit(",", 1)
    tx.execute(
        f"SELECT {fields}, CONVERT(varchar(27),{clock},126),Payload FROM {table} WHERE {where}", args
    )
    for row in tx:
        record = decode_canonical(row[-1], cls)
        # Style 126 can omit the fractional part at a whole second.
        projection = _project(record)
        _require(
            projection[:-1] == row[:-2]
            and projection[-1] == (row[-2] if "." in row[-2] else row[-2] + ".000000")
            and canonical_bytes(record) == row[-1],
            _CONFLICT,
        )
        yield record


def _xp(store, tx, scope, teams, events):
    exact = defaultdict(Fraction)
    display = defaultdict(Fraction)
    counts = defaultdict(int)
    for event in events:
        exact[event.team] += event.value
        display[event.team] += Fraction(display_decimal(event.value))
        counts[event.team] += 1
    if isinstance(store, SqlStore):
        where, args = _filter(scope, teams)
        table = store.resolve("focus.vTeamXp")
        tx.execute(f"SELECT Team,XpDisplay,Events FROM {table} WHERE {where}", args)
        observed = {team: (Fraction(value), count) for team, value, count in tx}
        _require(observed == {t: (display[t], counts[t]) for t in exact}, _CONFLICT)
    return dict(exact)


class RecognitionStore:
    def __init__(self, store, *, role="web"):
        self.store = store
        self.role = role

    @contextmanager
    def _transaction(self, scope, write=False):
        roles = ("evaluator",) if write else ("web", "app", "evaluator")
        _require(self.role in roles, "ROLE_MISMATCH")
        _text(scope, 128)
        _require(scope and scope.strip(), "SCOPE_MISMATCH")
        if isinstance(self.store, SqlStore):
            with self.store.transaction() as cur:
                # Serialize only the scoped award stream, not evaluation or source work.
                cur.execute(
                    """DECLARE @lock int;
                    EXEC @lock=sp_getapplock @Resource=%s,@LockMode=%s,
                      @LockOwner='Transaction',@LockTimeout=10000;
                    SELECT @lock""",
                    ("focus.Recognition:" + content_sha256(scope), "Exclusive" if write else "Shared"),
                )
                _require(cur.fetchone()[0] >= 0, "RECOGNITION_LOCK_UNAVAILABLE")
                yield cur
        elif write:
            with self.store.transaction("recognition:" + scope) as doc:
                yield doc
        else:
            yield self.store.get("recognition:" + scope)

    def _read(self, scope, teams, area):
        selected = None if teams is None else frozenset(teams)
        if selected:
            for team in selected:
                _text(team, 80)
        with self._transaction(scope) as tx:

            def read(name):
                records = _items(self.store, tx, scope, name, teams=selected)
                return tuple(sorted(records, key=_sort_key))

            if area in _META:
                return read(area)
            events = _items(self.store, tx, scope, "events", teams=selected)
            if area == "xp":
                return _xp(self.store, tx, scope, selected, events)
            values = tuple(sorted(events, key=_sort_key))
            return Snapshot(values, read("badges"), _xp(self.store, tx, scope, selected, values))

    def snapshot(self, scope, *, teams=None):
        return self._read(scope, teams, "snapshot")

    def events(self, scope, *, teams=None):
        return self._read(scope, teams, "events")

    def badges(self, scope, *, teams=None):
        return self._read(scope, teams, "badges")

    def xp(self, scope, *, teams=None):
        return self._read(scope, teams, "xp")

    def append(self, scope, events, badges=(), *, expected_version=None, expected_heads=None):
        """Commit a complete batch against the recognition and evaluation heads observed.

        Fixture lock order is history, then recognition. The history scope stays
        locked through recognition publication but is never modified here.
        """
        _require(self.role == "evaluator", "ROLE_MISMATCH")
        fixture = expected_heads is not None and not isinstance(self.store, SqlStore)
        history = self.store.transaction("history:" + scope) if fixture else nullcontext()
        with history as ledger, self._transaction(scope, write=True) as tx:
            batch = _Batch(self.store, tx, scope, events, badges, ledger)
            additions = batch.validate()
            if any(additions.values()):
                if expected_version is not None:
                    _require(expected_version == batch.version(), "HEAD_MOVED")
                if expected_heads is not None:
                    _require(expected_heads == batch.heads(), "HEAD_MOVED")
            for area, records in additions.items():
                _insert(self.store, tx, area, records)
            return Appended(*(len(additions[area]) for area in _META))


def _id(record):
    if isinstance(record, RecognitionEvent):
        return record.recognition_event_id
    return record.badge_award_id


def _prior_key(record):
    if record.supersedes:
        return None
    if record.event_type == "badge_earned":
        _require(record.revision % 2 == 1, _CONFLICT)
    n = record.revision - (2 if record.event_type == "badge_earned" else 1)
    return f"{record.base_key}#r{n}" if n > 0 else None


def _compatible(left, right):
    field = "created_at_utc" if isinstance(left, RecognitionEvent) else "awarded_at_utc"
    return left == replace(right, **{field: getattr(left, field)})


class _Batch:
    """Load just the predecessor, reversal and evidence keys touched by this batch."""

    def __init__(self, store, tx, scope, events, badges, ledger):
        self.ledger = ledger
        self.store, self.tx, self.scope = store, tx, scope
        self.pending = {"events": {}, "badges": {}}
        self.keys = {"events": set(), "badges": set()}
        self.evaluations = {}
        self.earned = {}
        self.goals = {}
        self.units = {}
        self.policies = set()
        for area, entries in (("events", events), ("badges", badges)):
            for record in entries:
                _require(type(record) is _META[area][2], _CONFLICT)
                _require(record.scope_key == scope, "SCOPE_MISMATCH")
                _text(record.team, 80)
                _text(record.dedupe_key, 256, ascii_only=True)
                _require(record.team.strip() and 1 <= record.revision < 2**31, _CONFLICT)
                identity = _id(record)
                existing = self.pending[area].setdefault(identity, record)
                _require(record is existing or _compatible(record, existing), _CONFLICT)
                self.keys[area].add(identity)
                if record.supersedes:
                    self.keys[area].add(record.supersedes)
                if area == "events":
                    self._event_keys(record)
                else:
                    _text(record.period, 160, ascii_only=True)
                    _require(
                        record.period and record.earning_evaluation_ids and record.earning_event_ids
                    )
                    self.keys["events"].update(record.earning_event_ids)
                    self._refs(record.earning_evaluation_ids, record.team)
        self.saved = {
            k: {_id(r): r for r in _items(store, tx, scope, k, ids=ids)} for k, ids in self.keys.items()
        }

    def _refs(self, refs, team):
        for ref in refs:
            if ref.startswith("EVL-"):
                _require(self.evaluations.setdefault(ref, team) == team)
            elif ref.startswith("REC-"):
                self.keys["events"].add(ref)
            elif ref.startswith("BDG-"):
                self.keys["badges"].add(ref)

    def _event_keys(self, e):
        _text(e.base_key, 240, ascii_only=True)
        _require(e.evidence_refs and all(e.evidence_refs))
        if not e.supersedes:
            _require(any(ref.startswith("EVL-") for ref in e.evidence_refs))
        if e.event_type in ("completion_credited", "gate_recovery"):
            _require(len(e.earning_unit_ids) == 1)
            prefix = "completion" if e.event_type == "completion_credited" else "gate"
            _require(e.base_key == f"{prefix}:{e.earning_unit_ids[0]}", _CONFLICT)
        if e.event_type == "badge_earned":
            badge_id = digest_id("BDG", (self.scope, e.dedupe_key))
            _require(badge_id in e.evidence_refs)
        if e.goal_id:
            _require(self.goals.setdefault(e.goal_id, e.team) == e.team)
        self.policies.add(e.policy_id)
        if e.event_type in (
            "completion_credited",
            "gate_recovery",
            "dependency_unlocked",
            "commitment_kept",
        ):
            _require(e.earning_unit_ids)
            # The permanent job record ties every cited earning unit to the
            # particular evaluation revision. An off-plan or missed row cannot earn.
            evaluations = [r for r in e.evidence_refs if r.startswith("EVL-")]
            _require(len(evaluations) == 1)
            for uid in e.earning_unit_ids:
                key = (evaluations[0], uid)
                self.earned[key] = self.earned.get(key, False) or e.event_type == "gate_recovery"
        for uid in e.earning_unit_ids:
            _require(self.units.setdefault(uid, e.team) == e.team)
        self._refs(e.evidence_refs, e.team)
        previous = _prior_key(e)
        if previous:
            self.keys["events"].add(digest_id("REC", (self.scope, previous)))
            self.keys["events"].add(digest_id("REC", (self.scope, "correction:" + previous)))

    def _get(self, area, key, team):
        row = self.saved[area].get(key) or self.pending[area].get(key)
        _require(row is not None and row.team == team)
        return row

    def _event(self, e, units):
        if e.supersedes:
            prior = self._get("events", e.supersedes, e.team)
            _require(
                not prior.supersedes
                and e.dedupe_key == "correction:" + prior.dedupe_key
                and e.value == -prior.value
                and e.goal_id == prior.goal_id
                and e.earning_unit_ids == prior.earning_unit_ids,
                "INVALID_RECOGNITION_REVERSAL",
            )
        elif previous := _prior_key(e):
            prior = self._get("events", digest_id("REC", (self.scope, previous)), e.team)
            reversal = self._get(
                "events", digest_id("REC", (self.scope, "correction:" + previous)), e.team
            )
            _require(
                reversal.supersedes == prior.recognition_event_id and prior.event_type == e.event_type,
                _CONFLICT,
            )
        for uid in e.earning_unit_ids:
            _require(uid in units and (not e.goal_id or e.goal_id == units[uid]))
        for ref in e.evidence_refs:
            if ref.startswith("REC-"):
                self._get("events", ref, e.team)
            elif ref.startswith("BDG-"):
                self._get("badges", ref, e.team)

    def _badge(self, badge):
        if badge.supersedes:
            prior = self._get("badges", badge.supersedes, badge.team)
            _require(
                prior.badge == badge.badge
                and prior.period == badge.period
                and prior.revision + 1 == badge.revision
                and prior.revoked != badge.revoked,
                _CONFLICT,
            )
        for ref in badge.earning_event_ids:
            event = self._get("events", ref, badge.team)
            _require(
                event.event_type
                in ("completion_credited", "gate_recovery", "commitment_kept", "dependency_unlocked")
            )

    def heads(self):
        if self.ledger is not None:
            return {
                series: key
                for series, (_, key) in self.ledger.get("evaluation_heads", {}).items()
                if self.ledger["evaluations"][key]["value"]["kind"] == "GOAL"
            }
        head = self.store.resolve("focus.EvaluationHead")
        evaluations = self.store.resolve("focus.Evaluation")
        where, args = _exact("h.ScopeKey", self.scope)
        self.tx.execute(
            f"""SELECT h.SeriesKey,h.EvaluationId FROM {head} h WITH (HOLDLOCK)
            JOIN {evaluations} e ON e.EvaluationId=h.EvaluationId
            WHERE {where} AND e.Kind='GOAL'""",
            args,
        )
        return dict(self.tx)

    def version(self):
        if not isinstance(self.store, SqlStore):
            return tuple(len(self.tx.get(k, {})) for k in _META)
        where, args = _filter(self.scope, None)
        counts = []
        for name, _, _ in _META.values():
            table = self.store.resolve("focus." + name)
            self.tx.execute(f"SELECT COUNT_BIG(*) FROM {table} WHERE {where}", args)
            counts.append(self.tx.fetchone()[0])
        return tuple(counts)

    def validate(self):
        additions = {k: [] for k in _META}
        for area, entries in self.pending.items():
            for key, row in entries.items():
                if key in self.saved[area]:
                    _require(_compatible(row, self.saved[area][key]), _CONFLICT)
                else:
                    additions[area].append(row)
        if not any(additions.values()):
            return additions
        units = (
            self._sql_references() if isinstance(self.store, SqlStore) else self._fixture_references()
        )
        for row in additions["events"]:
            self._event(row, units)
        for row in additions["badges"]:
            self._badge(row)
        return additions

    def _fixture_references(self):
        policies = self.store.get("policies").get("policies", {})
        _require(all(policies.get(k, {}).get("purpose") == "GRADING" for k in self.policies))
        if self.evaluations:
            history = (
                self.ledger if self.ledger is not None else self.store.get("history:" + self.scope)
            )
            records = history.get("evaluations", {})
            for identity, team in self.evaluations.items():
                value = records.get(identity, {}).get("value", {})
                _require(value.get("team") == team and value.get("kind") == "GOAL")
            for eid in {key[0] for key in self.earned}:
                for job in history.get("jobs", {}).get(eid, {}).values():
                    key = (eid, job["unit_id"])
                    if (
                        job["outcome"] == "done"
                        and key in self.earned
                        and (not self.earned[key] or job["origin"] == "planned")
                    ):
                        del self.earned[key]
            _require(not self.earned)
        if not self.goals and not self.units:
            return {}
        goals = self.store.get("publication:" + self.scope).get("goals", {})
        units = {
            u["id"]: g for g, goal in goals.items() for u in goal["units"] if u["id"] in self.units
        }
        if not self.goals.keys() <= goals.keys() or len(units) < len(self.units):
            doc = self.store.get("observations:" + self.scope)
            goals.update(doc.get("empty_goals", {}))
            for record in doc.get("amendments", {}).values():
                body = strict_loads(b64decode(record["payload_b64"], validate=True))
                if body["unit"]["id"] in self.units:
                    units[body["unit"]["id"]] = record["goal_id"]
        for uid, team in self.units.items():
            _require(uid in units and goals.get(units[uid], {}).get("team") == team)
        _require(all(goals.get(g, {}).get("team") == team for g, team in self.goals.items()))
        return units

    def _sql_references(self):
        def table(name):
            return self.store.resolve("focus." + name)

        def ids(keys):
            return canonical_bytes(sorted(keys)).decode()

        if self.policies:
            self.tx.execute(
                f"""SELECT PolicyId FROM {table("Policy")} WHERE Purpose='GRADING'
                AND PolicyId IN (SELECT value FROM OPENJSON(%s))""",
                (ids(self.policies),),
            )
            _require(self.policies == {r[0] for r in self.tx})
        where, args = _filter(self.scope, None)
        if self.evaluations:
            self.tx.execute(
                f"""SELECT EvaluationId,Team FROM {table("Evaluation")}
              WHERE {where} AND Kind='GOAL' AND EvaluationId IN (SELECT value FROM OPENJSON(%s))""",
                (*args, ids(self.evaluations)),
            )
            _require(dict(self.tx) == self.evaluations)
        if self.earned:
            self.tx.execute(
                f"""SELECT EvaluationId,UnitId,Origin FROM {table("JobOutcome")}
                WHERE {where} AND Outcome='done' AND EvaluationId IN
                (SELECT CONVERT(varchar(80),value) FROM OPENJSON(%s))""",
                (*args, ids({k[0] for k in self.earned})),
            )
            for eid, uid, origin in self.tx:
                if (eid, uid) in self.earned and (not self.earned[eid, uid] or origin == "planned"):
                    del self.earned[eid, uid]
            _require(not self.earned)
        if self.goals:
            self.tx.execute(
                f"""SELECT GoalId,Team FROM {table("FrozenGoal")}
              WHERE {where} AND GoalId IN (SELECT value FROM OPENJSON(%s))""",
                (*args, ids(self.goals)),
            )
            _require(dict(self.tx) == self.goals)
        units = {}
        if self.units:
            self.tx.execute(
                f"""WITH requested AS (SELECT CONVERT(varchar(80), value) AS uid FROM OPENJSON(%s)),
              units AS (
                SELECT UnitId,GoalId FROM {table("GoalUnit")} u JOIN requested r ON u.UnitId=r.uid
                UNION ALL
                SELECT UnitId,GoalId FROM {table("GoalAmendment")} a JOIN requested r ON a.UnitId=r.uid)
              SELECT u.UnitId,g.Team,g.GoalId FROM units u JOIN {table("FrozenGoal")} g ON g.GoalId=u.GoalId
              WHERE {where}""",
                (ids(self.units), *args),
            )
            for uid, team, goal in self.tx:
                _require(team == self.units.get(uid) and uid not in units)
                units[uid] = goal
            _require(len(units) == len(self.units))
        return units


def _insert(store, tx, area, records):
    if not records:
        return
    if not isinstance(store, SqlStore):
        saved = tx.setdefault(area, {})
        for row in records:
            saved[_id(row)] = strict_loads(canonical_bytes(row))
        return
    name, columns, _ = _META[area]
    table = store.resolve("focus." + name)
    params = ",".join(["%s"] * (columns.count(",") + 2))
    query = f"INSERT INTO {table} ({columns},Payload) VALUES ({params})"
    # Intra-batch FK parents precede children, regardless of caller order.
    records.sort(
        key=lambda row: (row.revision if area == "badges" else bool(row.supersedes), row.dedupe_key)
    )
    for start in range(0, len(records), 100):
        values = [(*_project(r), bytearray(canonical_bytes(r))) for r in records[start : start + 100]]
        tx.executemany(query, values, batch_size=100)
