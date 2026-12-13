"""Read only the frozen subject projections required by a card.

Run identifiers originate in a scoped week lineage, never in request parameters.
Only a team receipt read opens that team's proof. No private evidence document,
canonical manufacturing view or grading engine is needed.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

from focus.codec import content_sha256, strict_loads
from focus.data.gridiron_fixture import unpack
from focus.data.sql import SqlError

_TEAM = "FranchiseId Status OverallRating OffenseRating DefenseRating CanonicalStatus ReasonCodes"
_ATTRIBUTE = "AttributeCode Status RawValueDisplay SampleDisplay Rating ReasonCode"
_FRANCHISE_ATTRIBUTE = _ATTRIBUTE + " MeasureCode Weight SampleUnit PriorRating"
_MEASURE = (
    "MeasureCode AttributeCode Status NumeratorDisplay DenominatorDisplay NumeratorLabel "
    "DenominatorLabel Unit SourceObject SourceRows SourceDigestSha"
)
_FEED = "FeedCode CoverageStatus RowsRead CoveredThroughUtc IssueCode SourceDigestSha"


def _require(ok):
    if not ok:
        raise SqlError("GRIDIRON_CARD_READBACK_FAILED")


def _batch(group):
    rows = strict_loads(unpack(group["payload"]))
    _require(group["count"] == len(rows))
    return rows


def _rows(reader, table, columns, run_ids, *, subject=None):
    """Fixed columns, parameterized ids. Caller has already checked visibility."""
    if not run_ids:
        return []
    ids = tuple(run_ids)
    owner = (
        "SubjectId"
        if table == "MeasureReceipt"
        else "PlayerId"
        if table.startswith("Player")
        else "FranchiseId"
    )
    fields = list(dict.fromkeys(["RatingRunId", owner, *columns.split()]))
    if reader.state is not None:
        groups = reader.state.get(table, {})
        subjects = [subject] if subject else [f.id for f in reader.franchises]
        result = []
        for run in ids:
            for key in subjects:
                group = groups.get(run + ":" + key)
                if group is None:
                    continue
                _require(group["rating_run_id"] == run)
                for row in _batch(group):
                    _require(row[owner] == key and row["RatingRunId"] == run)
                    if table == "MeasureReceipt":
                        _require(row["SubjectKind"] == "FRANCHISE")
                    result.append({k: row[k] for k in fields})
        return result
    resolve = reader.store.resolve
    source = resolve("gridiron." + table)
    bindings = ",".join("%s" for _ in ids)
    selected = ",".join(f"x.[{k}]" for k in fields)
    query = f"""
        SELECT {selected} FROM {source} x
        JOIN {resolve("gridiron.RatingRun")} r ON r.RatingRunId=x.RatingRunId
        JOIN {resolve("gridiron.vLeagueWeek")} w ON w.WeekId=r.WeekId
        WHERE w.SeasonId=%s AND CONVERT(varbinary(256),w.ScopeKey)=%s
          AND r.Outcome='FROZEN' AND x.RatingRunId IN ({bindings})"""
    args = (reader.season.id, bytearray(reader.scope.encode("utf-16-le")), *ids)
    if subject:
        query += f" AND x.[{owner}]=%s"
        args += (subject,)
    if table == "MeasureReceipt":
        query += " AND x.SubjectKind='FRANCHISE'"
    with reader.store.transaction() as cur:
        cur.execute(query, args)
        rows = [dict(zip(fields, row, strict=True)) for row in cur.fetchall()]
    _require(all(r["RatingRunId"] in ids and (not subject or r[owner] == subject) for r in rows))
    return rows


def _decimal(value):
    return Decimal(value) if value is not None else None


def _fraction(value):
    return Fraction(value) if value is not None else None


def _codes(value):
    return tuple(value.split(",")) if value else ()


def team_ratings(reader, rating_run_id):
    """League-wide summary order is set here, never in the browser."""
    if rating_run_id is None:
        return []
    rows = _rows(reader, "FranchiseRating", _TEAM, [rating_run_id])
    _require({r["FranchiseId"] for r in rows} == {f.id for f in reader.franchises})
    rows.sort(
        key=lambda r: (
            r["OverallRating"] is None,
            -Decimal(r["OverallRating"] or 0),
            r["FranchiseId"],
        )
    )
    return [
        {
            "franchise_id": r["FranchiseId"],
            "status": r["Status"],
            "overall": _text(r["OverallRating"]),
            "offense": _text(r["OffenseRating"]),
            "defense": _text(r["DefenseRating"]),
            "reasons": list(_codes(r["ReasonCodes"])),
        }
        for r in rows
    ]


def _text(value):
    return str(value) if value is not None else None


@dataclass(frozen=True, slots=True)
class _Unit:
    """The display only needs the unit, never the exact evidence for a player."""

    subject_id: str
    code: str
    unit: str


def _attributes(reader, run_id, team_id, player_id=None):
    source = _rows(reader, "FranchiseAttribute", _FRANCHISE_ATTRIBUTE, [run_id], subject=team_id)
    by_code = {r["AttributeCode"]: r for r in source}
    attrs = []
    units = []
    c = reader.contracts
    if player_id:
        source = _rows(reader, "PlayerAttribute", _ATTRIBUTE, [run_id], subject=player_id)
    _require(by_code.keys() == set(c.AttributeCode))
    _require(len(source) == len(by_code) and {r["AttributeCode"] for r in source} == by_code.keys())
    for r in source:
        code = c.AttributeCode(r["AttributeCode"])
        team = by_code[code]
        measure = c.MeasureCode(team["MeasureCode"])
        if player_id:
            # The player prior is the same revision's stored team attribute (P24-11).
            enabled = code in reader.policy.player_attributes
            weight = reader.policy.player_weights_overall.get(code, 0)
            prior = team["Rating"] if enabled else None
        else:
            enabled = True
            prior, weight = team["PriorRating"], team["Weight"]
        attrs.append(
            c.Attribute(
                code,
                measure,
                c.AttributeStatus(r["Status"]),
                _decimal(r["Rating"]),
                _fraction(r["RawValueDisplay"]),
                _fraction(r["SampleDisplay"]),
                _decimal(prior),
                Fraction(weight),
                r["ReasonCode"],
            )
        )
        if enabled and team["SampleUnit"]:
            units.append(_Unit(player_id or team_id, measure, team["SampleUnit"]))
    return tuple(attrs), tuple(units)


def history(reader, heads, selected, *, team=None, person=None, detail=False):
    """Resolve one subject across authorized weeks. Load its detail for one revision."""
    c = reader.contracts
    # Never read hidden player weeks or unrequested, superseded subject rows.
    visible = {
        w.current_rating_run_id
        for w in reader.weeks
        if w.id != selected.week_id and w.current_rating_run_id
    } & {h.id for h in heads}
    visible.add(selected.id)
    if person is not None:
        _require(selected.id in person and len({pid for pid, _ in person.values()}) == 1)
        visible &= person.keys()
        subject = person[selected.id][0]
        rows = _rows(
            reader,
            "PlayerRating",
            "FranchiseId Status OverallRating ReasonCode",
            visible,
            subject=subject,
        )
    else:
        subject = team.id
        rows = _rows(reader, "FranchiseRating", _TEAM, visible, subject=subject)
    by_run = {row["RatingRunId"]: row for row in rows}
    versions = []
    for h in heads:
        row = by_run.get(h.id)
        attrs = teams = people = fits = units = ()
        if row and person:
            _require(row["FranchiseId"] == person[h.id][1])
            if detail and h == selected and row["Status"] == "READY":
                attrs, units = _attributes(reader, h.id, row["FranchiseId"], subject)
                fits = tuple(
                    c.PositionFit(subject, f["PositionCode"], Decimal(f["FitRating"]))
                    for f in _rows(
                        reader, "PlayerPositionFit", "PositionCode FitRating", [h.id], subject=subject
                    )
                )
            people = (
                c.PlayerRating(
                    subject,
                    row["FranchiseId"],
                    c.PlayerStatus(row["Status"]),
                    _decimal(row["OverallRating"]),
                    attrs,
                    _codes(row["ReasonCode"]),
                ),
            )
        elif row:
            if detail and h == selected and row["Status"] != "UNKNOWN":
                attrs, units = _attributes(reader, h.id, subject)
            teams = (
                c.FranchiseRating(
                    subject,
                    c.RatingStatus(row["Status"]),
                    _decimal(row["OverallRating"]),
                    _decimal(row["OffenseRating"]),
                    _decimal(row["DefenseRating"]),
                    attrs,
                    _codes(row["ReasonCodes"]),
                    "",
                    row["CanonicalStatus"],
                ),
            )
        versions.append(
            c.RatingRunResult(
                h.id,
                h.week_id,
                h.revision,
                h.inputs_sha,
                h.outcome,
                teams,
                people,
                fits,
                (),
                units,
                (),
                reason=h.reason,
                supersedes=h.supersedes,
            )
        )
    return tuple(versions)


def _feeds(reader, run):
    keys = _FEED.split()
    if reader.state is not None:
        rows = []
        for group in reader.state.get("FeedReceipt", {}).values():
            if group["rating_run_id"] == run.id:
                for r in _batch(group):
                    _require((r["WeekId"], r["RatingRevision"]) == (run.week_id, run.revision))
                    rows.append(r)
    else:
        with reader.store.transaction() as cur:
            cur.execute(
                f"SELECT {','.join(keys)} FROM {reader.store.resolve('gridiron.FeedReceipt')} "
                "WHERE WeekId=%s AND RatingRevision=%s",
                (run.week_id, run.revision),
            )
            rows = [dict(zip(keys, row, strict=True)) for row in cur.fetchall()]
    _require(content_sha256(sorted(f["SourceDigestSha"] for f in rows)) == run.inputs_sha)
    feeds = []
    for f in sorted(rows, key=lambda row: row["FeedCode"]):
        stamp = f["CoveredThroughUtc"]
        if isinstance(stamp, datetime):
            stamp = stamp.replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")
        feeds.append(
            {
                "feed": f["FeedCode"],
                "coverage": f["CoverageStatus"],
                "rows": f["RowsRead"],
                "covered_through": stamp,
                "issue": f["IssueCode"],
                "digest": f["SourceDigestSha"],
            }
        )
    return feeds


def receipts(reader, run, franchise_id):
    """Return scoped public columns and the six check outcomes only."""
    (record,) = _rows(
        reader, "FranchiseRating", "Payload ReconciliationSha", [run.id], subject=franchise_id
    )
    proof = strict_loads(record["Payload"])["proof"]
    _require(proof["franchise_id"] == franchise_id)
    digest = content_sha256({"checks": proof["checks"], "inputs_sha": proof["inputs_sha"]})
    _require(record["ReconciliationSha"] == digest)
    checks = [
        {"id": check["id"], "passed": check["passed"]}
        for check in sorted(proof["checks"], key=lambda row: row["id"])
    ]
    _require([c["id"] for c in checks] == ["R1", "R2", "R3", "R4", "R5", "R6"])
    attrs = {
        a["MeasureCode"]: a
        for a in _rows(
            reader, "FranchiseAttribute", _FRANCHISE_ATTRIBUTE, [run.id], subject=franchise_id
        )
    }
    rows = _rows(reader, "MeasureReceipt", _MEASURE, [run.id], subject=franchise_id)
    expected = {a["MeasureCode"] for a in attrs.values() if a["Status"] != "UNAVAILABLE"}
    _require(len(attrs) == len(reader.contracts.AttributeCode))
    _require(len(rows) == len(expected) and {m["MeasureCode"] for m in rows} == expected)
    measures = []
    for m in sorted(rows, key=lambda row: row["AttributeCode"]):
        a = attrs[m["MeasureCode"]]
        _require((a["AttributeCode"], a["Status"]) == (m["AttributeCode"], m["Status"]))
        measures.append(
            {
                "attribute": m["AttributeCode"],
                "measure": m["MeasureCode"],
                "status": m["Status"],
                "numerator": _text(m["NumeratorDisplay"]),
                "numerator_label": m["NumeratorLabel"],
                "denominator": _text(m["DenominatorDisplay"]),
                "denominator_label": m["DenominatorLabel"],
                "unit": m["Unit"],
                "raw": _text(a["RawValueDisplay"]),
                "sample": _text(a["SampleDisplay"]),
                "sample_unit": a["SampleUnit"],
                "source_object": m["SourceObject"],
                "source_rows": m["SourceRows"],
                "digest": m["SourceDigestSha"],
            }
        )
    return {
        "feeds": _feeds(reader, run),
        "measures": measures,
        "reconciliation": {"sha": digest, "checks": checks},
    }
