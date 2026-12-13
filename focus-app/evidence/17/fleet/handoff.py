"""Classify open jobs at the next observation from the verified second-shift schedule."""

from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.calendar import ShiftPolicy, build_shift
from focus.codec import canonical_bytes, strict_loads
from focus.engine.commitments import incumbent_from_candidate, record_accepted_incumbent
from focus.timebase import from_minute

from .trial import DAY, execute, inspect, setup, shift_inputs


def handoff(role):
    saved = strict_loads(Path(__file__).with_name(f"{role}.json").read_bytes())
    with TemporaryDirectory() as tmp:
        cfg, policies, store, cuts = setup(Path(tmp))
        services, ctx, first, s1 = execute(cfg, policies, store, cuts[0], {})
        inspect(s1, ctx, first)
        head = record_accepted_incumbent(services, incumbent_from_candidate(ctx, first))
        assert head == saved["accepted_prior"]
        done, person, _ = shift_inputs(ctx, first, cuts[1], role)
        _, current, plan, s2 = execute(cfg, policies, store, cuts[1], done, person, head)
        inspect(s2, current, plan)
        assert s2["decision_digest"] == saved["repair"]["decision_digest"]
        shift = build_shift(DAY, 3, ShiftPolicy.from_policy(policies.planning), cfg.site)
        cutoff = from_minute(shift.start) - timedelta(minutes=20)
        observed = cutoff - timedelta(minutes=5)
        segments = defaultdict(list)
        for a in plan.assignments:
            segments[a.phase.job.id].append(a)
        counts = Counter()
        pending = []
        for row in plan.dispositions:
            job = row["job"]
            release = row["release_minute"]
            assignments = segments[job]
            if row["disposition"] == "VERIFIED_COMPLETE":
                counts["complete_before_shift_2"] += 1
            elif release is not None and from_minute(release) <= observed:
                counts["completed_during_shift_2"] += 1
            elif not any(a.start < observed for a in assignments):
                counts["deferred_unstarted" if release is None else "scheduled_unstarted"] += 1
            else:
                work_end = max(a.end for a in assignments if a.phase.kind == "WORK")
                qa = [a for a in assignments if a.phase.kind == "FINAL_QA"]
                assert work_end <= observed and qa and release is not None
                qa_start = min(a.start for a in qa)
                qa_end = max(a.end for a in qa)
                assert qa_end > observed
                status = "inspection_in_progress" if qa_start < observed else "awaiting_inspection"
                counts[status] += 1
                pending.append(
                    {
                        "job": current.snapshot.census.label(job),
                        "status": status,
                        "work_end": work_end,
                        "inspection_start": qa_start,
                        "inspection_end": qa_end,
                    }
                )
        assert sum(counts.values()) == 800
        return {
            "s2_decision_digest": s2["decision_digest"],
            "s3_cutoff": cutoff,
            "as_of": observed,
            "counts": counts,
            "zero_remaining_production": sorted(pending, key=lambda r: r["job"]),
        }


if __name__ == "__main__":
    print(
        canonical_bytes(
            {
                "scope": "Synthetic progress assuming the second shift follows its plan. No third-shift solve.",
                "rule": "R9.9 blocks IN_PROGRESS jobs with zero remaining production minutes.",
                **{role: handoff(role) for role in ("inspector", "mechanic")},
            }
        ).decode()
    )
