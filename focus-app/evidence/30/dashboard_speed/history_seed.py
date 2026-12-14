"""One team, 75 sampled shifts, 150 job codes repeated on 50 historical aircraft."""

from contextlib import nullcontext
from datetime import date, timedelta
from fractions import Fraction as F

from focus.calendar import ShiftPolicy, build_shift
from focus.codec import content_sha256
from focus.commands import demo_clock
from focus.config import load_settings
from focus.contracts.evaluation import Components
from focus.data.history_store import History, JobOutcome, TeamShift
from focus.performance import history, score
from focus.runtime import build_services
from focus.timebase import from_minute


def seed(directory):
    cfg = load_settings(
        {"FOCUS_ROLE": "evaluator", "FOCUS_MODE": "fixture", "FOCUS_RUNTIME_DIR": str(directory)}
    )
    svc = build_services(cfg, clock=demo_clock(cfg, True))
    svc.repositories.sources.register(svc.policies.grading)
    policy = ShiftPolicy.from_policy(svc.policies.planning)
    scope, team = cfg.scope_key, "PROD-A"
    store = svc.repositories.plans.store
    slot = "history:" + scope
    # Batch the seed into one fixture generation. The web server reopens it normally.
    with store.transaction(slot) as journal:

        class Batch:
            def get(self, key):
                return store.get(key)

            def transaction(self, key):
                assert key == slot
                return nullcontext(journal)

        writer = History(Batch())
        for i in range(75):
            day = date(2026, 7, 1) + timedelta(days=i * 91 // 74)
            shift = build_shift(day, 1, policy, cfg.site)
            end = from_minute(shift.end)
            jobs = tuple(
                JobOutcome(
                    f"WORK-{j % 150:03d}",
                    None,
                    "done" if j % 10 else "missed",
                    F(60),
                    False,
                    1201 + j // 150,
                    causes=None if j % 10 else "NO_REASON_ON_RECORD",
                )
                for j in range(i * 100, (i + 1) * 100)
            )
            row = TeamShift(
                day, 1, from_minute(shift.start), end, scope, "SOUTH", None, None, None, jobs
            )
            evidence = {"shift": row, "job_names": {j.soi: "Synthetic assembly" for j in jobs}}
            evaluation = score.build_evaluation(
                scope_key=scope,
                series_key=history.series(svc, team, shift.id),
                revision=1,
                supersedes=None,
                goal_id=None,
                team=team,
                shift_id=shift.id,
                cutoff_utc=end,
                knowledge_time_utc=end,
                policy=svc.policies.grading,
                goal_set_sha=content_sha256((team, shift.id)),
                evidence_sha=content_sha256(evidence),
                components=Components(F(6000), F(6000), F(), F(6000), F(5400), F(), F(), F(), F(), ()),
            )
            saved = writer.append_evaluation(evaluation, 0, evidence, 365, svc.clock.now(), row)
            assert saved.jobs_inserted == 100
