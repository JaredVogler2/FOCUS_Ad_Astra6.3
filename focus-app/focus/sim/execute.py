"""Synthetic shop-floor experiment. Executable plans remain immutable throughout execution."""

from collections import Counter, deque
from dataclasses import dataclass, field
from fractions import Fraction
from math import ceil, log

from focus.engine.crew_selection import choose_crew
from focus.sim.engine import exact, spm, utc
from focus.sim.feedback import finish, inject_rework
from focus.sim.recognition import Outcome
from focus.sim.traits import stream
from focus.timebase import from_minute, to_minute


@dataclass
class Progress:
    """Persist completed phase effort across cuts, including work too late for that capture."""

    minutes: Counter = field(default_factory=Counter)
    complete: dict = field(default_factory=dict)
    started: dict = field(default_factory=dict)
    finished_jobs: set = field(default_factory=set)
    delayed: dict = field(default_factory=dict)
    injections: dict = field(default_factory=dict)


def selected_skips(seed, shift, goal, trait):
    if not goal or not trait.skip_share:
        return set()
    units = list(goal.units)
    if trait.skip_selector == "HARDEST":
        units.sort(key=lambda u: -u.standard_person_minutes)
    elif trait.skip_selector == "GATING":
        units.sort(key=lambda u: u.tier != "MUST")
    else:
        stream(seed, "skip", goal.team, shift.id).shuffle(units)
    target = goal.b0 * Fraction(str(trait.skip_share))
    result = set()
    for unit in units:
        if target <= 0:
            break
        result.add((unit.phase.id, unit.segment or 1))
        target -= unit.standard_person_minutes
    return result


def _slots(shift, start, duration):
    """Preserve protected intervals and stop at shift end. There is no implicit overtime."""
    slots = []
    for left, right in shift.regular_windows:
        left = max(left, start)
        if left >= right:
            continue
        end = min(left + duration, right)
        slots.append((left, end, False))
        duration -= end - left
        if duration == 0:
            return tuple(slots)
    return ()


def _requirements(ctx, pid):
    """Resolve zero-duration AND releases into their immediate terminal activities."""
    todo = list(ctx.preds[pid])
    seen = set()
    while todo:
        edge = todo.pop()
        if edge.pred in seen:
            continue
        seen.add(edge.pred)
        phase = ctx.phases.get(edge.pred)
        if phase is None:
            yield edge, None
        elif phase.status == "COMPLETE":
            continue
        elif phase.kind == "RELEASE":
            todo.extend(ctx.preds[phase.id])
        else:
            yield edge, phase


def _owner(phase):
    return phase.role_demands[0].team if phase.role_demands else None


def _downstream(ctx, phase):
    queue = deque([phase.id])
    seen = {phase.id}
    while queue:
        for edge in ctx.succs[queue.popleft()]:
            if edge.succ in seen:
                continue
            seen.add(edge.succ)
            successor = ctx.phases[edge.succ]
            if successor.kind == "WORK" and _owner(successor) != _owner(phase):
                return successor
            queue.append(edge.succ)
    return None


class Floor:
    def __init__(
        self, replica, seed, floor, traits, progress, shift, by_team, record, short, late, disruptions
    ):
        self.replica, self.con = replica, replica.con
        self.seed, self.floor, self.progress, self.shift = seed, floor, progress, shift
        self.by_team = by_team
        self.traits = {team: traits.get(team, floor.typical()) for team in by_team}
        self.short = short
        self.late = late
        self.disruptions = disruptions
        self.record = record
        self.ctx = record.ctx
        self.ledger = self.ctx.new_ledger()
        self.skip = set()
        self.earned = Counter()
        self.blocked_segments = set()
        self.persons = self.ctx.snapshot.sections["workforce"].people
        self.actual_ends = {}
        self.executed = []
        self.prior = progress.minutes.copy()
        self.scheduled = Counter()
        self.injected = set()
        for team, goal in by_team.items():
            self.skip.update(selected_skips(seed, shift, goal, self.traits[team]))
        elapsed = sorted(
            nodes[0].parent_elapsed_minutes
            for nodes in self.ctx.job_phases.values()
            if nodes[0].status == "OPEN"
        )
        self.q75 = elapsed[(len(elapsed) * 3) // 4] if elapsed else 0

    def _rng(self, name, a):
        return stream(self.seed, name, a.phase.id, a.segment, self.shift.id)

    def _hard(self, phase, pool, start, end):
        if phase.parent_elapsed_minutes >= self.q75:
            return True
        members = self.ctx.pool_members(pool.id)
        return any(
            d.bundle
            and 4 * sum(self.ctx.qualifies(p, d.bundle, start, end) for p in members) < len(members)
            for d in phase.role_demands
        )

    def _required(self, phase, when, duration):
        """Return earliest physical start and the actual latest blocking predecessor."""
        earliest = self.ctx.job_floor(phase.job)[0]
        blocking = None
        for edge, pred in _requirements(self.ctx, phase.id):
            if pred is None:
                ready, _, _ = self.ctx.release_floor(edge.pred)
            elif edge.type in {"SS", "SF"}:
                ready = self.progress.started.get(pred.id)
            else:
                ready = self.progress.complete.get(pred.id)
            bound = (
                ready + edge.lag_minutes - (duration if edge.type in {"FF", "SF"} else 0)
                if ready is not None
                else self.shift.end
            )
            if bound > earliest:
                earliest, blocking = bound, pred
        return max(when, earliest), blocking

    def _wait(self, a, when, until, pred):
        root = self.progress.delayed.get(pred.id, "TEAM")
        for left, right in self.shift.regular_windows:
            start, end = max(when, left), min(right, until)
            if end > start:
                self.con.execute(
                    "INSERT INTO exec_wait VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        a.pool.team,
                        self.shift.id,
                        utc(start),
                        utc(end),
                        (end - start) * len(a.crew),
                        pred.id,
                        _owner(pred),
                        root,
                        a.phase.id,
                    ),
                )
        return root

    def _disruption(self, a, phase, when):
        team = a.pool.team
        cause = self.disruptions.get(team)
        if not cause or team in self.injected:
            return None
        proof = f"INJECT:{self.shift.id}:{phase.id}"
        if cause in {"CAPACITY_SHORTAGE", "SKILL_SHORTAGE"}:
            prefix = "ABSENT" if cause == "CAPACITY_SHORTAGE" else "REVOKED"
            proof = f"{prefix}:{a.crew[0].person.id}"
            self.late.add(a.crew[0].person.native_id)
        if cause == "LATE_PART":
            proof = f"KIT:{phase.id}"
            self.short[phase.line, phase.key.job.native_id] = proof
        if cause == "CROSS_TEAM_PREDECESSOR":
            pred = next(
                (
                    p
                    for _, p in _requirements(self.ctx, phase.id)
                    if p and _owner(p) != team and p.id not in self.progress.complete
                ),
                None,
            )
            if pred is None:
                return None
            proof = pred.id
        if cause == "REWORK_INJECTION":
            if phase.kind != "WORK":
                return None
            origin = next((t for t in self.replica.fixture.spec.teams if t != team), None)
            if not origin:
                return None
            inject_rework(
                self.replica, self.shift, from_minute(when), phase.key.job, origin, 120, proof, phase.id
            )
        self.injected.add(team)
        return Outcome("MISSED", cause, proof, root="EXTERNAL")

    def _defect(self, a, phase, when, trait):
        if not self.floor.defect_found or phase.kind != "WORK":
            return 0, None
        if self._rng("defect", a).random() >= self.floor.defect_found:
            return 0, None
        stopped = self._rng("quality_stop", a).random() < trait.quality_stop
        evidence = f"NCR:{phase.id}:{self.shift.id}"
        origin = a.pool.team
        self.con.execute(
            "INSERT INTO exec_defect VALUES (?,?,?,?,?,?,?)",
            (origin, self.shift.id, phase.id, "STOPPED" if stopped else "ESCAPED", origin, 0, evidence),
        )
        if stopped:
            return ceil(self._rng("halt", a).lognormvariate(log(180), 0.5)), evidence
        recipient = _downstream(self.ctx, phase)
        if recipient is not None:
            minutes = ceil(self._rng("rework", a).lognormvariate(log(120), 0.5))
            inject_rework(
                self.replica,
                self.shift,
                from_minute(when),
                recipient.key.job,
                origin,
                minutes,
                evidence,
                recipient.id,
            )
            self.progress.injections[recipient.id] = evidence
        return 0, None

    def _record_finish(self, a, phase, start, end, minutes):
        progress = self.progress
        progress.minutes[phase.id] += minutes
        progress.started.setdefault(phase.id, start)
        if progress.minutes[phase.id] < phase.elapsed_minutes:
            return
        progress.complete[phase.id] = end
        job = phase.key.job
        if (
            phase.kind in {"IP_QA", "FINAL_QA"}
            and self._rng("qa_reject", a).random() < self.floor.qa_reject
        ):
            owner = _owner(self.ctx.job_phases[phase.job][0])
            origin = owner if self._rng("upstream", a).random() < self.floor.upstream_defect else None
            inject_rework(
                self.replica, self.shift, from_minute(end), job, origin, 104, f"QA:{a.id}", phase.id
            )
        nodes = [p for p in self.ctx.job_phases[phase.job] if p.kind != "RELEASE"]
        if phase.job not in progress.finished_jobs and all(p.id in progress.complete for p in nodes):
            progress.finished_jobs.add(phase.job)
            finish(
                self.replica,
                job,
                min(progress.started[p.id] for p in nodes),
                max(progress.complete[p.id] for p in nodes),
            )

    def _attempt(self, a, offplan=False):
        phase = self.ctx.phases[a.phase.id]
        team, goal = a.pool.team, self.by_team[a.pool.team]
        trait = self.traits[team]
        shift = self.shift
        job = phase.key.job
        when = to_minute(a.start) if not offplan else self.actual_ends.get(team, shift.start)
        planned = to_minute(a.end) - to_minute(a.start)
        self.scheduled[phase.id] += planned
        if phase.id in self.progress.complete:
            return Outcome("DONE_BEFORE_SHIFT", "VERIFIED_COMPLETE_BEFORE_SHIFT_START")
        if self.scheduled[phase.id] <= self.prior[phase.id]:
            # An early PROGRESS event is not a verified whole-phase completion (A83).
            return Outcome("MISSED", "COMPLETION_CREDITED_ELSEWHERE_OR_LATE")
        if phase.id in self.blocked_segments:
            return Outcome("MISSED", "SAME_TEAM_PREDECESSOR", phase.id)
        if not offplan:
            target = trait.completion_target
            if (
                (phase.id, a.segment) in self.skip
                or (target is not None and self.earned[team] >= goal.b0 * Fraction(str(target)))
                or self._rng("deviation", a).random() < trait.deviation
            ):
                return Outcome("MISSED", "NO_REASON_ON_RECORD", skipped=True)
            if injected := self._disruption(a, phase, when):
                return injected
            for seat in a.crew:
                if seat.person.native_id in self.late:
                    return Outcome(
                        "MISSED", "CAPACITY_SHORTAGE", f"ABSENT:{seat.person.id}", root="EXTERNAL"
                    )
        if phase.id in self.progress.injections:
            return Outcome(
                "MISSED", "REWORK_INJECTION", self.progress.injections.pop(phase.id), root="EXTERNAL"
            )
        short = self.short.get((job.line, job.native_id))
        if short or self._rng("kit", a).random() < self.floor.kit_shortage:
            return Outcome("MISSED", "LATE_PART", short or f"KIT:{phase.id}", root="EXTERNAL")
        if offplan and self.ctx.calendar.eligible(job.line, shift).status != "allowed":
            return Outcome("MISSED", "NONWORKING_DAY")
        duration = ceil(
            planned
            * self._rng("duration", a).lognormvariate(0, self.floor.duration_sigma)
            / trait.efficiency
        )
        ready, pred = self._required(phase, when, duration)
        discretionary = None
        if ready > when and pred:
            can_oos = (
                pred.job != phase.job
                and phase.kind == "WORK"
                and (not offplan or trait.backfill == "ANY_AVAILABLE")
            )
            if can_oos and self._rng("oos", a).random() < trait.oos_work:
                discretionary = self._rng("discretionary", a).random() < trait.oos_discretionary_share
                ready = max(when, self.ctx.job_floor(phase.job)[0])
            else:
                until = min(ready, when + planned)
                root = self._wait(a, when, until, pred) if not offplan else "TEAM"
                if not _slots(shift, ready, duration):
                    cause = (
                        "CROSS_TEAM_PREDECESSOR" if _owner(pred) != team else "SAME_TEAM_PREDECESSOR"
                    )
                    return Outcome("MISSED", cause, pred.id, root=root)
        if a.segment > 1 and phase.id not in self.progress.started:
            return Outcome("MISSED", "SAME_TEAM_PREDECESSOR", phase.id)
        if not _slots(shift, ready, duration):
            return Outcome("MISSED", "DURATION_OVERRUN")
        halt, evidence = self._defect(a, phase, ready, trait)
        ready += halt
        slots = _slots(shift, ready, duration)
        if not slots and halt:
            return Outcome(
                "MISSED",
                "QUALITY_OR_SAFETY_STOP",
                evidence,
                stop_kind="QUALITY_OR_SAFETY_STOP",
                root="EXTERNAL",
            )
        pool = self.ctx.pool_for(team, shift)
        if pool is None:
            return Outcome("MISSED", "NO_REASON_ON_RECORD")
        if offplan and (slots[0][0] >= shift.cutoff_instant or slots[-1][1] > to_minute(a.start)):
            return Outcome("MISSED", "OUTSIDE_PULL_WINDOW")
        bundle = phase.role_demands[0].bundle if len(phase.role_demands) == 1 else None
        choice, reason = choose_crew(
            self.ctx,
            self.ledger,
            phase_id=phase.id,
            assignment_id=a.id,
            line=job.line,
            team=team,
            shift_id=shift.id,
            pool_id=pool.id,
            count=len(a.crew),
            bundle=bundle,
            segments=slots,
            exact_crew=None if offplan else tuple(seat.person.id for seat in a.crew),
        )
        if not choice:
            if halt:
                return Outcome(
                    "MISSED",
                    "QUALITY_OR_SAFETY_STOP",
                    evidence,
                    stop_kind="QUALITY_OR_SAFETY_STOP",
                    root="EXTERNAL",
                )
            return Outcome("MISSED", "DURATION_OVERRUN", reason)
        people = tuple(self.persons[p].key.native_id for p in choice.crew)
        if any(p in self.late for p in people):
            return Outcome("MISSED", "NO_REASON_ON_RECORD")
        self.ledger.commit(choice.booking)
        start, end = slots[0][0], slots[-1][1]
        self.actual_ends[team] = max(end, self.actual_ends.get(team, 0))
        self.progress.delayed.pop(phase.id, None)
        if not offplan:
            self.earned[team] += spm(self.ctx, a)
        self._record_finish(a, phase, start, end, planned)
        return Outcome(
            "EARNED",
            start=start,
            end=end,
            people=people,
            worked=duration * len(people),
            hard=self._hard(phase, pool, start, end),
            oos=discretionary,
        )

    def run(self):
        for a in self.record.assignments:
            if a.shift_id != self.shift.id:
                continue
            result = self._attempt(a)
            if result.status == "MISSED" and result.cause != "COMPLETION_CREDITED_ELSEWHERE_OR_LATE":
                self.progress.delayed[a.phase.id] = result.root
                self.blocked_segments.add(a.phase.id)
                if result.evidence:
                    self.con.execute(
                        "INSERT OR IGNORE INTO exec_disruption VALUES (?,?,?,?,?)",
                        (self.shift.id, a.pool.team, a.phase.id, result.cause, result.evidence),
                    )
            self.executed.append((a, result, False))
        for a in self.record.assignments:
            if (
                not self.shift.end
                <= to_minute(a.start)
                <= self.shift.end + self.floor.pull_horizon_minutes
            ):
                continue
            team = a.pool.team
            trait = self.traits[team]
            idle = self.shift.end - self.actual_ends.get(team, self.shift.start)
            if (
                trait.backfill == "NONE"
                or idle < self.floor.idle_threshold_minutes
                or self._rng("pull", a).random() >= trait.pull_ahead
                or a.segment > 1
            ):
                continue
            result = self._attempt(a, offplan=True)
            if result.status == "EARNED":
                self.executed.append((a, result, True))
        return self.executed


def capacity(con, shift, replica, absences, by_team):
    for team, size in replica.fixture.members_per_shift.items():
        available = shift.regular_cap * (size - absences[team]) * replica.fixture.spec.utilization
        goal = by_team.get(team)
        con.execute(
            "INSERT INTO plan_capacity VALUES (?,?,?,?,?,?)",
            (shift.id, team, size, exact(available), exact(goal.b0 if goal else None), absences[team]),
        )
