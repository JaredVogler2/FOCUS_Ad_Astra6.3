# Kiro CLI | One internal shadow replay

After review of the discovery spec, save this brief as REPLAY.md in the approved private project. In Kiro CLI use the following goal.

```text
/goal --max 5 Implement and verify the offline replay in REPLAY.md using the approved internal spec. Preserve the objective and validator. No production writes or publication. Report blockers and measured results separately.
```

## Scope

- Implement the smallest adapter to the existing input contract for one approved cut. Use the internal runner for data processing. No personal or raw source data in chat, prompts, version control or logs. Only run approved read-only extracts. Use a separate protected offline store for snapshots and test results. No real signing, dispatch, writes to business systems or new recurring jobs.
- Respect known-at-cut time and business time, revisions, explicit removals and held work. Prove inventory parity against a full independent source census and check every binding input. Test late corrections, partial feeds, mixed revisions and missing deletes. A missing row from a partial pull cannot delete work. If evidence is missing, block the affected claim and complete the synthetic checks.
- Use the approved runner and pinned core. If the repo's proposed GitLab/Python profile applies, verify driver configuration and actual transfer timings. Do not assume a master-order delta covers other feeds. Avoid reimplementing the solver, validator or money logic in SQL.
- Compare the recorded planner plan if reconstructable, the current FOCUS plan and one challenger. Keep prior protected work identical. Check each executable first shift independently. Freeze its chosen actions, including any deliberate idle capacity, and project remaining work through delivery with the same continuation policy, cut, assumptions and budget. Ensure the forecast cannot silently replace the first shift or double book people. Label conditional dependencies. Verify the first-shift decisions survived unchanged.
- Evaluate all plans with the same independent checks. Use the canonical economic comparator. Never add future information to the decision. Keep realized outcomes separate for later calibration. If the planner record lacks assignment detail, report that limitation and compare only the reconstructable alternatives.
- Repeat the same cut to check deterministic decisions under fixed work limits. Measure real elapsed times separately. Record source retrieval, admission, scheduling by plan, validation, persistence, signing, publication and authorized display where actually tested. An offline run cannot pass an unmeasured publication gate.

## Exit

Produce the internal scorecard, tests, commands, source reconciliation, unresolved gaps and one planner-readable explanation of a changed assignment. Do not expose sensitive output or label any run live-verified from fixture evidence. If historical data is unavailable, deliver a tested prospective capture design and identify the earliest valid evaluation point.
