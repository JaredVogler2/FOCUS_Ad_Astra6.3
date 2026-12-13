"""Read-only, scoped weekly evidence. The manufacturing service owns all pooled ratios."""

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from focus.codec import canonical_bytes, content_sha256
from focus.gridiron.cards import player_card_gate
from focus.gridiron.contracts import CoverageStatus as Coverage
from focus.gridiron.contracts import FeedCode as Feed
from focus.gridiron.contracts import (
    FeedReceipt,
    GateContext,
    MeasureReceipt,
    Participant,
    PlayerKind,
    Reconciliation,
    WeekEvidence,
)
from focus.gridiron.contracts import MeasureCode as Measure
from focus.gridiron.identity import gridiron_id, identity_token, validate_identity_policy
from focus.gridiron.policy import gridiron_policy_errors
from focus.gridiron.roster import Membership, active_in, can_roster, effective_decision
from focus.gridiron.serializers import feed_digest
from focus.performance import score as canonical


@dataclass(frozen=True, slots=True)
class EvidenceReader:
    inputs: object
    settings: object
    grading: object
    franchises: tuple
    players: tuple = ()
    enrollments: tuple = ()
    roster: tuple = ()


def feed_receipts(
    week, shifts, jobs, goals, units, coverage, defects, watermark, *, revision=1, personal=None
):
    receipts = []

    def add(code, rows, refs, count, *, through=watermark, status=None, issue=None):
        digest = feed_digest(rows)
        current = through is not None and through >= week.cutoff_utc
        if status is None:
            status = (
                Coverage.ROWS
                if count
                else (Coverage.CERTIFIED_EMPTY if current else Coverage.NOT_PROBED)
            )
            if not current:
                issue = "WATERMARK_BEFORE_CUTOFF"
        receipts.append(
            FeedReceipt(
                gridiron_id("GFD", week.id, revision, code, digest),
                week.id,
                revision,
                code,
                status,
                through,
                count,
                digest,
                feed_digest(set(refs)),
                issue,
            )
        )

    add(
        Feed.TEAM_SHIFT_PERFORMANCE,
        [(s.evaluation_id, s.revision) for s in shifts],
        (s.evaluation_id for s in shifts),
        len(shifts),
    )
    add(
        Feed.JOB_OUTCOME,
        [(j.evaluation_id, j.seq, content_sha256(j)) for j in jobs],
        (j.evaluation_id for j in jobs),
        len(jobs),
    )
    add(
        Feed.GOAL_UNITS,
        [(g.goal_id, g.membership_sha) for g in goals],
        (g.goal_id for g in goals),
        len(units),
    )
    status = Coverage(coverage.status) if coverage else Coverage.NOT_PROBED
    through = coverage.covered_through_utc if coverage else None
    issue = None
    if (
        not coverage
        or status not in (Coverage.ROWS, Coverage.CERTIFIED_EMPTY)
        or not coverage.complete
        or status == Coverage.CERTIFIED_EMPTY
        and defects
    ):
        issue = "FEED_NOT_CERTIFIED"
    elif through is None or through < week.cutoff_utc:
        issue = "WATERMARK_BEFORE_CUTOFF"
    # A scope can have a populated head but no defects in this particular week.
    add(
        Feed.DEFECT_EVIDENCE,
        [(d.evidence_id, d.content_sha) for d in defects],
        ([coverage.observation_run_id] if coverage else []) + [d.evidence_id for d in defects],
        coverage.rows_seen if coverage else 0,
        through=through,
        status=status,
        issue=issue,
    )
    if personal is not None:
        for code, (rows, refs) in personal.items():
            add(code, rows, refs, len(rows))
    return tuple(sorted(receipts, key=lambda r: r.code))


def _people(repo, context, season, week, evals, goals, units, key):
    """Token lookup precedes all assignment processing. Retain only opted-in unit references."""
    scope = context.league.scope
    validate_identity_policy(context.policy)
    decisions = defaultdict(list)
    people = {
        p.id: p
        for p in repo.players
        if p.league_id == context.league.id and p.kind == PlayerKind.SYNTHETIC_PERSON
    }
    franchises = {f.id: f for f in repo.franchises}
    for item in repo.enrollments:
        if item.season_id == season.id and item.player_id in people:
            decisions[item.player_id].append(item)
    opted = {}
    for entry in repo.roster:
        if entry.player_id not in people or not active_in(entry, season.id, week.number):
            continue
        person = people[entry.player_id]
        if effective_decision(decisions[person.id], week.cutoff_utc) != "OPT_IN":
            continue
        if not person.token or person.token in opted or not entry.membership_sha:
            raise ValueError("CANONICAL_VIEW_DRIFT")
        opted[person.token] = (person, franchises[entry.franchise_id])
    if not opted:
        return (), None
    if not key:
        raise ValueError("PLAYER_CARDS_DISABLED")
    authority = {}
    for row in repo.inputs.team_authority(scope, week=week.number):
        token = identity_token(key, scope, row.person_id)
        if token not in opted:
            continue
        if row.scope_key != scope:
            raise ValueError("CANONICAL_VIEW_DRIFT")
        membership = Membership(row.snapshot_id, token, row.effective_team, row.effective_basis)
        if token in authority and authority[token] != membership:
            raise ValueError("CANONICAL_VIEW_DRIFT")
        authority[token] = membership
    valid = {}
    participants = []
    teams, crew = [], []
    snapshots, plans = set(), set()
    for token, (player, franchise) in opted.items():
        proof = authority.get(token)
        refusal = can_roster(player, franchise, proof, "OPT_IN")
        if refusal:
            participants.append(Participant(player.id, franchise.id, (), (refusal,)))
            continue
        teams.append((player.id, proof.receipt_sha))
        snapshots.add(proof.snapshot_id)
        valid[token] = (player, franchise)
    plan = {g.goal_id: g.plan_id for g in goals}
    index = {
        (u.evaluation_id, plan[u.goal_id], u.job_id, u.phase_kind, u.segment_ordinal): u for u in units
    }
    if len(index) != len(units):
        raise ValueError("CANONICAL_VIEW_DRIFT")
    by_player = defaultdict(list)
    if valid:
        for row in repo.inputs.crew_rows(scope, evals):
            token = identity_token(key, scope, row.person_id)
            if token not in valid:
                continue
            if row.scope_key != scope:
                raise ValueError("CANONICAL_VIEW_DRIFT")
            person, franchise = valid[token]
            if row.team != franchise.focus_team:
                continue
            unit = index.get(
                (row.evaluation_id, row.plan_id, row.job_id, row.phase_kind, row.segment_ordinal)
            )
            if unit is None:
                continue
            # A synthetic placeholder is never a named member of the demonstration roster.
            if row.is_synthetic:
                continue
            if type(row.crew_size) is not int or row.crew_size <= 0:
                raise ValueError("CANONICAL_VIEW_DRIFT")
            by_player[person.id].append((unit.unit_id, row.crew_size))
            crew.append((row.assignment_id, person.id, unit.unit_id, row.crew_size))
            plans.add(row.plan_id)
    for person, franchise in valid.values():
        participants.append(Participant(person.id, franchise.id, tuple(sorted(by_player[person.id]))))
    return tuple(sorted(participants, key=lambda x: x.player_id)), {
        Feed.CREW_MEMBERSHIP: (crew, plans),
        Feed.TEAM_MEMBERSHIP: (teams, snapshots),
    }


def collect_week_evidence(repo, league, season, week, policy, *, identity_key=None, revision=1):
    context = GateContext(league, policy, repo.settings)
    scope = league.scope
    franchises = tuple(repo.franchises)

    def rejected(code):
        return WeekEvidence(week, franchises, (), feed_digest(()), context, repo.grading, code)

    if gridiron_policy_errors(policy) or season.policy_id != policy.policy_id:
        return rejected("GRIDIRON_POLICY_INVALID")
    if (
        repo.settings.scope_key != scope
        or season.league_id != league.id
        or week.season_id != season.id
        or any(f.league_id != league.id for f in franchises)
        or len({f.focus_team for f in franchises}) != len(franchises)
        or not franchises
        or type(revision) is not int
        or revision < 1
    ):
        return rejected("CANONICAL_VIEW_DRIFT")
    try:
        reader = repo.inputs
        teams = {f.focus_team for f in franchises}
        shifts = tuple(reader.team_shifts(scope, teams, week.iso_week))
        evals = {s.evaluation_id for s in shifts}
        if len(evals) != len(shifts) or any(
            s.scope_key != scope
            or s.team not in teams
            or s.production_day.isocalendar()[:2] != (int(week.iso_week[:4]), int(week.iso_week[-2:]))
            for s in shifts
        ):
            return rejected("CANONICAL_VIEW_DRIFT")
        jobs = tuple(reader.job_outcomes(scope, evals))
        goals = tuple(reader.goals_of_record(scope, evals))
        units = tuple(reader.goal_units(scope, {g.goal_id for g in goals}))
        coverage = reader.defect_feed_coverage(scope)
        defects = tuple(reader.defect_origins(scope, week.start_utc, week.end_utc))
        watermark = reader.evaluate_watermark(scope)
        if (
            any(r.scope_key != scope for rows in (jobs, goals, units, defects) for r in rows)
            or (coverage and coverage.scope_key != scope)
            or any(not week.start_utc <= d.ingested_at_utc < week.end_utc for d in defects)
        ):
            return rejected("CANONICAL_VIEW_DRIFT")
        persons = personal = None
        if player_card_gate(context) is None:
            persons, personal = _people(repo, context, season, week, evals, goals, units, identity_key)
        feeds = feed_receipts(
            week,
            shifts,
            jobs,
            goals,
            units,
            coverage,
            defects,
            watermark,
            revision=revision,
            personal=personal,
        )
        return WeekEvidence(
            week,
            franchises,
            feeds,
            feed_digest(r.source_digest_sha for r in feeds),
            context,
            repo.grading,
            None,
            shifts,
            jobs,
            goals,
            units,
            defects,
            persons,
        )
    except (KeyError, AttributeError, TypeError, ValueError, OSError) as exc:
        code = getattr(exc, "code", None)
        return rejected(
            "FEED_UNREADABLE"
            if isinstance(exc, OSError) or code == "FEED_UNREADABLE"
            else "CANONICAL_VIEW_DRIFT"
        )


_LABELS = {
    Measure.PLAN_ADHERENCE: ("Planned minutes done (Cp)", "Expected minutes (D)"),
    Measure.OUTPUT_ATTAINMENT: ("Credited minutes (Cp + Uc)", "Expected minutes (D)"),
    Measure.SEQUENCE_DISCIPLINE: ("Out-of-sequence minutes", "Expected minutes (D)"),
    Measure.FIRST_PASS_QUALITY: ("Defects traced to the team", "Verified completions"),
    Measure.GATE_RECOVERY: ("Behind-gate minutes earned", "Behind-gate minutes expected"),
}
_INVERSE = {Measure.FIRST_PASS_QUALITY, Measure.SEQUENCE_DISCIPLINE}


def _fraction(top, bottom, code):
    if top is None or not bottom:
        return None
    ratio = min(Fraction(1), Fraction(top, bottom))
    return 1 - ratio if code in _INVERSE else ratio


def _measure(subject, code, top, bottom, refs, digest, raw, reason=None):
    top = Fraction(top) if top is not None else None
    bottom = Fraction(bottom) if bottom is not None else None
    if reason is None and not bottom:
        reason = "NO_SAMPLE" if bottom == 0 else "INPUT_UNKNOWN"
    return MeasureReceipt(
        subject,
        code,
        top,
        bottom,
        "jobs" if code == Measure.FIRST_PASS_QUALITY else "minutes",
        *_LABELS[code],
        None if reason else raw,
        bottom,
        tuple(sorted(set(refs))),
        digest,
        reason,
    )


def _outcomes(units, jobs):
    if len({u.unit_id for u in units}) != len(units):
        return {}, "GOAL_PAYLOAD_INCOMPLETE"
    result = {}
    for job in jobs:
        if job.unit_id:
            if job.unit_id in result:
                return {}, "UNIT_OUTCOME_MISSING"
            result[job.unit_id] = job
    for u in units:
        if u.spm is None or u.behind_factor is None:
            return {}, "GOAL_PAYLOAD_INCOMPLETE"
        j = result.get(u.unit_id)
        if (
            j is None
            or j.evaluation_id != u.evaluation_id
            or j.job_id != u.job_id
            or j.outcome not in ("done", "excused", "missed", "open")
        ):
            return {}, "UNIT_OUTCOME_MISSING"
        if j.outcome == "open":
            return {}, "UNIT_OUTCOME_OPEN"
    return result, None


def _recovery(subject, units, outcomes, problem):
    behind = [u for u in units if u.behind_factor]
    refs = [u.unit_id for u in behind]
    digest = feed_digest(
        (
            u.unit_id,
            u.spm,
            u.behind_factor,
            outcomes[u.unit_id].outcome if u.unit_id in outcomes else None,
        )
        for u in behind
    )
    earned = expected = None
    if not problem:
        earned = sum((u.spm for u in behind if outcomes[u.unit_id].outcome == "done"), Fraction())
        expected = sum(
            (u.spm for u in behind if outcomes[u.unit_id].outcome in ("done", "missed")), Fraction()
        )
    code = Measure.GATE_RECOVERY
    return _measure(
        subject, code, earned, expected, refs, digest, _fraction(earned, expected, code), problem
    )


def _members(evidence, franchise):
    return tuple(s for s in evidence.shifts if s.team == franchise.focus_team)


def franchise_meta(evidence):
    result = {}
    for franchise in evidence.franchises:
        members = _members(evidence, franchise)
        policies = {m.policy_sha for m in members}
        pool = canonical.pooled(m.components for m in members)
        result[franchise.id] = (
            next(iter(policies)) if len(policies) == 1 else None,
            feed_digest(m.evaluation_id for m in members),
            pool.D,
        )
    return result


def _coverage(evidence):
    feeds = {f.code: f for f in evidence.feeds}
    defect = feeds.get(Feed.DEFECT_EVIDENCE)
    if (
        defect is None
        or defect.status not in (Coverage.ROWS, Coverage.CERTIFIED_EMPTY)
        or defect.issue == "FEED_NOT_CERTIFIED"
    ):
        yield "DEFECT_FEED_NOT_CERTIFIED"
    elif (
        defect.issue
        or not defect.covered_through_utc
        or defect.covered_through_utc < evidence.week.cutoff_utc
    ):
        yield "DEFECT_FEED_BEHIND"
    for code in (Feed.TEAM_SHIFT_PERFORMANCE, Feed.JOB_OUTCOME, Feed.GOAL_UNITS):
        record = feeds.get(code)
        if not record or record.status not in (Coverage.ROWS, Coverage.CERTIFIED_EMPTY) or record.issue:
            yield "FEED_NOT_CERTIFIED"


def franchise_inputs(evidence, franchise, policy):
    team, subject = franchise.focus_team, franchise.id
    members = _members(evidence, franchise)
    jobs = tuple(j for j in evidence.jobs if j.team == team)
    units = tuple(u for u in evidence.units if u.team == team)
    goals = tuple(g for g in evidence.goals if g.team == team)
    defects = tuple(d for d in evidence.defects if d.origin_team == team)
    pooled = canonical.pooled(m.components for m in members)
    reasons = list(_coverage(evidence))
    if not evidence.grading or any(m.policy_sha != evidence.grading.semantic_sha for m in members):
        status = "unknown"
        reasons.extend((*canonical.period_reasons(members), "GRADING_POLICY_MISMATCH"))
    else:
        status, _, _, issues = canonical.status_and_score(
            pooled, evidence.grading, canonical.period_reasons(members)
        )
        reasons.extend(issues)
    ratios = canonical.ratios(pooled) if status in ("official", "demonstration") else None
    refs = [m.evaluation_id for m in members]
    digest = feed_digest((m.evaluation_id, m.revision) for m in members)
    problem = "INPUT_UNKNOWN" if status == "unknown" else None
    measures = [
        _measure(
            subject,
            Measure.PLAN_ADHERENCE,
            pooled.Cp,
            pooled.D,
            refs,
            digest,
            ratios.adherence if ratios else None,
            problem,
        ),
        _measure(
            subject,
            Measure.OUTPUT_ATTAINMENT,
            pooled.credited_minutes,
            pooled.D,
            refs,
            digest,
            ratios.attainment if ratios else None,
            problem,
        ),
        _measure(
            subject,
            Measure.SEQUENCE_DISCIPLINE,
            pooled.oos_affected,
            pooled.D,
            refs,
            digest,
            1 - ratios.oos_affected_share if ratios else None,
            problem,
        ),
    ]
    completed = [j for j in jobs if j.outcome in ("done", "unplanned")]
    code = Measure.FIRST_PASS_QUALITY
    issue = next((r for r in reasons if r.startswith("DEFECT_FEED_")), None)
    count = None if issue else len(defects)
    measures.append(
        _measure(
            subject,
            code,
            count,
            len(completed),
            [d.evidence_id for d in defects] + [f"{j.evaluation_id}#{j.seq}" for j in completed],
            content_sha256(
                (
                    sorted((j.evaluation_id, j.seq) for j in completed),
                    sorted((d.evidence_id, d.content_sha) for d in defects),
                )
            ),
            _fraction(count, len(completed), code),
            issue,
        )
    )
    outcomes, issue = _outcomes(units, jobs)
    frozen = {
        u.id: (g.goal_id, u.job.id, u.standard_person_minutes, u.behind_factor)
        for g in goals
        for u in g.payload.units
    }
    if any(frozen.get(u.unit_id) != (u.goal_id, u.job_id, u.spm, u.behind_factor) for u in units):
        issue = "GOAL_PAYLOAD_INCOMPLETE"
    if {m.goal_id for m in members if m.goal_id} != {g.goal_id for g in goals} or (
        sum(g.unit_count for g in goals) != len(units)
    ):
        issue = "GOAL_PAYLOAD_INCOMPLETE"
    if issue:
        reasons.append(issue)
    measures.append(_recovery(subject, units, outcomes, issue))
    return tuple(measures), status, tuple(dict.fromkeys(reasons))


def measure_receipts(evidence, franchise, policy):
    return list(franchise_inputs(evidence, franchise, policy)[0])


def player_inputs(evidence, franchise, policy):
    if not evidence.persons or player_card_gate(evidence.context) is not None:
        return
    index = {u.unit_id: u for u in evidence.units if u.team == franchise.focus_team}
    jobs = [j for j in evidence.jobs if j.team == franchise.focus_team]
    for member in evidence.persons:
        if member.franchise_id != franchise.id:
            continue
        subject = member.player_id
        if member.reasons:
            yield subject, (), 0, member.reasons
            continue
        refs = {ref for ref, _ in member.assignments}
        units = tuple(index[r] for r in sorted(refs) if r in index)
        outcomes, issue = _outcomes(units, jobs)
        if len(units) != len(member.assignments):
            issue = "INPUT_PURGED"
        counted = [u for u in units if not issue and outcomes[u.unit_id].outcome in ("done", "missed")]
        sample = sum((u.spm for u in counted), Fraction()) if not issue else None
        digest = feed_digest(
            (u.unit_id, u.spm, outcomes[u.unit_id].outcome, outcomes[u.unit_id].out_of_sequence)
            for u in counted
        )

        def item(code, amount, subject=subject, issue=issue, sample=sample, refs=refs, digest=digest):
            return _measure(
                subject,
                code,
                amount if not issue else None,
                sample,
                refs,
                digest,
                _fraction(amount, sample, code),
                issue,
            )

        items = (
            item(
                Measure.PLAN_ADHERENCE,
                sum((u.spm for u in counted if outcomes[u.unit_id].outcome == "done"), Fraction()),
            ),
            item(
                Measure.SEQUENCE_DISCIPLINE,
                sum((u.spm for u in counted if outcomes[u.unit_id].out_of_sequence), Fraction()),
            ),
            _recovery(subject, units, outcomes, issue),
        )
        yield subject, items, len({u.evaluation_id for u in counted}), ((issue,) if issue else ())


def _display(value):
    return None if value is None else str(canonical.round_half_up(value, 6))


def _minute_checks(jobs, pool):
    planned = [j for j in jobs if j.outcome not in ("unplanned", "no_plan")]

    def minutes(rows):
        values = tuple(j.minutes for j in rows)
        return None if None in values else sum(values, Fraction())

    actual = (
        minutes(j for j in planned if j.outcome == "done"),
        minutes(planned),
        minutes(j for j in planned if j.outcome == "excused"),
        minutes(j for j in jobs if j.outcome == "unplanned"),
        minutes(j for j in planned if j.out_of_sequence),
    )
    return tuple(map(_display, (pool.Cp, pool.B, pool.E, pool.U, pool.oos_affected))), tuple(
        map(_display, actual)
    )


def reconcile(evidence, franchise, receipts, rating):
    from focus.gridiron.ratings import validate_composition

    if evidence.context.policy.reconciliation != "FAIL_CLOSED":
        raise ValueError("GRIDIRON_POLICY_INVALID")
    checks = []

    def add(code, expected, observed, passed=None):
        checks.append(
            {
                "id": code,
                "expected": expected,
                "observed": observed,
                "passed": expected == observed if passed is None else passed,
            }
        )

    members = _members(evidence, franchise)
    pool = canonical.pooled(m.components for m in members)
    jobs = [j for j in evidence.jobs if j.team == franchise.focus_team]
    add("R1", *_minute_checks(jobs, pool))
    ids = {s.evaluation_id for s in members}
    # A canonical no-plan shift has no job records. Require a neutral result,
    # no goal and exact empty quantities before accepting the empty relation.
    empty = {
        s.evaluation_id
        for s in members
        if s.status == "neutral" and s.goal_id is None and s.components == canonical.pooled(())
    }
    add("R2", feed_digest(ids - empty), feed_digest({j.evaluation_id for j in jobs}))
    ratios = canonical.ratios(pool)
    verified = (
        {}
        if ratios is None
        else {
            Measure.PLAN_ADHERENCE: (pool.Cp, pool.D, ratios.adherence),
            Measure.OUTPUT_ATTAINMENT: (pool.credited_minutes, pool.D, ratios.attainment),
            Measure.SEQUENCE_DISCIPLINE: (pool.oos_affected, pool.D, 1 - ratios.oos_affected_share),
        }
    )
    index = {r.code: r for r in receipts}

    def matches(attr):
        row = index.get(attr.measure)
        if (
            row is None
            or not row.denominator
            or attr.raw is None
            or row.sample != attr.sample
            or row.sample != row.denominator
        ):
            return False
        if row.code in (Measure.GATE_RECOVERY, Measure.FIRST_PASS_QUALITY):
            return attr.raw == row.raw == _fraction(row.numerator, row.denominator, row.code)
        return attr.raw == row.raw and verified.get(row.code) == (
            row.numerator,
            row.denominator,
            row.raw,
        )

    ready = [a for a in rating.attributes if a.status == "READY"]
    add("R3", len(ready), sum(bool(matches(a)) for a in ready))
    add("R4", True, validate_composition(rating, evidence.context.policy))
    add(
        "R5",
        True,
        all(r.subject_id == franchise.id and b"GPL-" not in canonical_bytes(r) for r in receipts),
    )
    if evidence.persons is None or player_card_gate(evidence.context) is not None:
        add("R6", None, None)
    else:
        amounts = {u.unit_id: u.spm for u in evidence.units if u.team == franchise.focus_team}
        sample = Fraction()
        valid = True
        for p in evidence.persons:
            if p.franchise_id == franchise.id:
                for uid, crew in p.assignments:
                    if not amounts.get(uid) or type(crew) is not int or crew <= 0:
                        valid = False
                    else:
                        sample += amounts[uid] / crew
        add("R6", str(pool.B), str(sample), valid and sample <= pool.B)
    # A late correction on another team cannot rewrite this team's proof.
    binding = content_sha256(
        (franchise.id, sorted(ids), sorted((r.code, r.source_digest_sha) for r in receipts))
    )
    return Reconciliation(franchise.id, tuple(checks), binding)
