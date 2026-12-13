"""Read-only range experiments on a disposable SQLite database with invented facts.

All public measurements concern pooled, verified physical work only. This is a
standalone lab, with no imported application code and no scoring function.
"""

from __future__ import annotations

import hmac
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from fractions import Fraction

WINDOW = 400
CAUSES = ("parts_or_kit", "predecessor", "inspection", "tooling", "rework_tag", "no_reason")
PAGE = 20


@dataclass(frozen=True)
class Selection:
    building: str
    first: date
    last: date
    team: str | None = None
    position: int | None = None
    shift: int | None = None


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=date.isoformat).encode()


def connection(path, *, reader=True):
    db = sqlite3.connect(path.as_uri() + ("?mode=ro" if reader else ""), uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA cache_size=-8192")
    db.execute("PRAGMA mmap_size=0")
    db.execute("PRAGMA temp_store=FILE")
    db.execute("PRAGMA threads=0")
    if reader:
        db.execute("PRAGMA query_only=ON")
    return db


def windows(first, last):
    while first <= last:
        end = min(last, first + timedelta(days=WINDOW - 1))
        yield first, end
        first = end + timedelta(days=1)


def _filter(q, subject):
    if (
        type(q.first) is not date
        or type(q.last) is not date
        or q.first > q.last
        or type(q.building) is not str
        or type(subject) is not str
        or (q.team is not None and type(q.team) is not str)
        or (q.position is not None and (type(q.position) is not int or q.position not in range(-1, 4)))
        or (q.shift is not None and (type(q.shift) is not int or q.shift not in (1, 2, 3)))
    ):
        raise ValueError("INVALID_FILTER")
    params = {
        "subject": subject,
        "building": q.building,
        "first": q.first.isoformat(),
        "last": q.last.isoformat(),
    }
    where = "o.building=:building AND o.day BETWEEN :first AND :last"
    for name, value in (("team", q.team), ("position", q.position), ("shift", q.shift)):
        if value is not None:
            where += " AND o." + name + "=:" + name
            params[name] = value
    return where, params


# Membership is frozen on each obligation. No LIKE, string normalization,
# role-supplied widening, UI-side filtering or concatenated user literals.
_ALLOWED = """EXISTS (SELECT 1 FROM grants AS g WHERE g.subject=:subject
    AND g.building=o.building AND g.team=o.team)"""
_CURRENT = """s.revision=(SELECT max(r.revision) FROM summary AS r
    WHERE r.id=o.id AND r.revision<=:revision)"""


def authorize(db, subject, q):
    where, params = _filter(q, subject)
    db.execute("BEGIN")
    try:
        if not db.execute(
            "SELECT 1 FROM grants WHERE subject=:subject AND building=:building LIMIT 1", params
        ).fetchone():
            raise PermissionError("OUT_OF_SCOPE")
        # A parent result must never silently hide an inaccessible member.
        if (
            db.execute(
                "SELECT 1 FROM obligations o WHERE " + where + " AND NOT " + _ALLOWED + " LIMIT 1",
                params,
            ).fetchone()
            or not db.execute(
                "SELECT 1 FROM obligations o WHERE " + where + " AND " + _ALLOWED + " LIMIT 1", params
            ).fetchone()
        ):
            raise PermissionError("OUT_OF_SCOPE")
        revision, first, last = db.execute("SELECT revision,first,last FROM state").fetchone()
        if params["first"] < first or params["last"] > last:
            raise ValueError("OUTSIDE_HISTORY")
        params["revision"] = revision
        params["retained"] = (date.fromisoformat(last) - timedelta(days=89)).isoformat()
        return where, params
    except BaseException:
        db.rollback()
        raise


def _finish(db, params):
    db.commit()
    if params["revision"] != db.execute("SELECT revision FROM state").fetchone()[0]:
        raise ValueError("REVISION_DRIFT")


def _summary_sql(where):
    losses = ",".join(f"SUM(s.{name}) AS {name}" for name in CAUSES)
    return f"""SELECT o.policy, COUNT(DISTINCT o.slot) AS shifts, COUNT(*) AS slices,
        SUM(o.frozen) AS frozen, SUM(o.added) AS added,
        SUM(s.id IS NULL) AS missing, SUM(s.pending) AS pending,
        SUM(s.unknown) AS unknown, SUM(s.verified) AS verified,
        SUM(CASE WHEN s.id IS NULL THEN o.frozen+o.added ELSE s.unresolved END) AS unresolved,
        SUM(CASE WHEN s.revision>1 THEN 1 ELSE 0 END) AS corrected,
        SUM(CASE WHEN s.unresolved=0 THEN s.verified END) AS complete_verified,
        SUM(CASE WHEN s.unresolved=0 THEN o.frozen+o.added END) AS complete_planned,
        {losses}
        FROM obligations AS o LEFT JOIN summary AS s ON s.id=o.id AND {_CURRENT}
        WHERE {where} AND {_ALLOWED}
        GROUP BY o.policy"""


def _ratio(num, den):
    if not den:
        return None
    share = Fraction(num, den)
    return [share.numerator, share.denominator]


def _output(totals, revision, n):
    groups = []
    for policy, row in sorted(totals.items()):
        frozen, added = row["frozen"], row["added"]
        denominator = frozen + added
        loss = {key: row[key] for key in CAUSES}
        if row["verified"] + sum(loss.values()) + row["unresolved"] != denominator:
            raise ValueError("UNRECONCILED_MINUTES")
        complete = (
            row["unresolved"] == 0
            and row["missing"] == 0
            and row["unknown"] == 0
            and row["pending"] == 0
        )
        groups.append(
            {
                "policy": policy,
                "shifts": row["shifts"],
                "slices": row["slices"],
                "corrected_slices": row["corrected"],
                "frozen": frozen,
                "approved_added": added,
                "planned": denominator,
                "verified_observed": row["verified"] if denominator > row["unresolved"] else None,
                "unresolved": row["unresolved"],
                "missing_slices": row["missing"],
                "unknown_units": row["unknown"],
                "pending_units": row["pending"],
                "observed_miss_by_primary_cause": loss if denominator > row["unresolved"] else None,
                "coverage": "COMPLETE" if complete else "INCOMPLETE",
                "verified_fraction": _ratio(row["verified"], denominator) if complete else None,
                "complete_slices_only": {
                    "planned": row["complete_planned"],
                    "verified": row["complete_verified"] if row["complete_planned"] else None,
                    "fraction": _ratio(row["complete_verified"], row["complete_planned"]),
                },
            }
        )
    if len(groups) != 1:
        status = "MIXED_POLICY"
    else:
        status = groups[0]["coverage"]
    return {
        "revision": revision,
        "windows": n,
        "policies": groups,
        "status": status,
        "verified_fraction": groups[0]["verified_fraction"] if status == "COMPLETE" else None,
    }


def summary(db, subject, q, *, progress=None):
    where, params = authorize(db, subject, q)
    try:
        sql = _summary_sql(where)
        totals = {}
        for n, (first, last) in enumerate(windows(q.first, q.last), 1):
            params.update(first=first.isoformat(), last=last.isoformat())
            for row in db.execute(sql, params):
                member = totals.setdefault(row["policy"], {})
                for key in row.keys()[1:]:
                    # NULL sums here mean no observations. The independent
                    # coverage fields withhold any unsupported fraction.
                    member[key] = member.get(key, 0) + (row[key] or 0)
            if progress and not progress(n, last):
                raise InterruptedError("CANCELLED")
        _finish(db, params)
        return _output(totals, params["revision"], n)
    finally:
        if db.in_transaction:
            db.rollback()


def _sign(secret, context, key):
    return hmac.digest(secret, encode([context, key]), "sha256").hex()


def _after(secret, context, token):
    if not token:
        return ("", 0, -1)
    try:
        if type(token) is not str or len(token) > 192:
            raise ValueError
        raw, tag = token.rsplit(".", 1)
        if not hmac.compare_digest(_sign(secret, context, raw), tag):
            raise ValueError
        day, rid, jid = json.loads(raw)
        return day, rid, jid
    except (ValueError, TypeError):
        raise ValueError("INVALID_OR_STALE_CURSOR") from None


def misses(db, subject, q, secret, *, cursor=None, cause=None):
    """Compact job outcomes stay available. Deep evidence has a separate retention clock."""
    if cause is not None and cause not in CAUSES:
        raise ValueError("INVALID_CAUSE")
    where, params = authorize(db, subject, q)
    try:
        context = [subject, asdict(q), params["revision"], cause]
        day, rid, jid = _after(secret, context, cursor)
        params.update(day=day, rid=rid, jid=jid, limit=PAGE + 1)
        if cause is not None:
            where += " AND j.cause=:cause"
            params["cause"] = cause
        sql = f"""SELECT o.day,o.shift,o.team,o.position,o.id,j.job,j.line,j.soi,j.minutes,j.cause,
            j.revision, CASE WHEN o.day<:retained THEN 'DETAILS_EXPIRED' ELSE 'IN_WINDOW' END AS evidence
            FROM obligations AS o CROSS JOIN summary AS s CROSS JOIN outcomes AS j
            WHERE {where} AND {_ALLOWED}
            AND s.id=o.id AND {_CURRENT}
            AND j.id=s.id AND j.revision=s.revision AND j.status='MISSED'
            AND o.day>=:day AND (o.day,o.id,j.job)>(:day,:rid,:jid)
            ORDER BY o.day,o.id,j.job LIMIT :limit"""
        rows = [dict(row) for row in db.execute(sql, params)]
        _finish(db, params)
        following = None
        if len(rows) > PAGE:
            last = rows[PAGE - 1]
            key = encode([last["day"], last["id"], last["job"]]).decode()
            following = key + "." + _sign(secret, context, key)
        return {"revision": params["revision"], "rows": rows[:PAGE], "next": following}
    finally:
        if db.in_transaction:
            db.rollback()
