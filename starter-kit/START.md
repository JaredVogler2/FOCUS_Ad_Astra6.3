# FOCUS | First engineering cycle

**Decision to make**  
Which feasible assignments should crews receive next shift to minimize modeled late-delivery cost across all open aircraft, subject to protected commitments?

For setup and a first Crew assignment, choose the [GovCloud guide](guides/FOCUS-Kiro-GovCloud.md) or [general Kiro and Codex guide](guides/FOCUS-Kiro-Codex.md). See the [latest handoff](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3#codex-and-kiro-handoff) for benchmark evidence and branch status. Record the revision used for each experiment.

## Start two independent tasks

1. In the company-approved project, give Kiro IDE the contents of [the discovery brief](kiro/01-discovery.md). Use a Requirements-First feature spec with an approved model, then Analyze Requirements. Have operations and finance review the disputed assumptions. Use [the CLI brief](kiro/02-replay.md) for implementation. Use a fresh session for review. Keep internal mappings, private tests and results inside the company.
2. In a separate synthetic checkout, give Codex [the goal](codex/01-economic-goal.md). For example, if the file is available at that relative path, enter `/goal Execute codex/01-economic-goal.md against the current FOCUS checkout. Stop after one benchmarked proposal and evidence for review.` Use Astra 6.3 Ultra for independent benchmark, search and verification work. Use Max to work through a single difficult algorithm if needed.
3. Let Kiro Crew work from [the isolated test spec](kiro/03-crew-tests.md) in a clean synthetic workspace with no database tools, secrets or sensitive context. Review the proposed cases in chat before running tests in an isolated test checkout. Give one person or session sole ownership of shared stage records and integration.
4. Bring a reviewed core revision into the approved internal build if company policy permits it. Pin it, run existing tests, then evaluate it on held-out shifts with [the scorecard](REVIEW.md). Keep the incumbent available. No agent should dispatch work. Start with read-only shadow recommendations.

## Keep both environments in sync

Maintain one deterministic scheduling core, one contract version and one authoritative implementation per rule. Keep source adapters, identity configuration, real fixtures, mappings, logs and infrastructure in the internal project. Keep the public project synthetic. Never use a public fork as the internal workspace. Do not give a live database tool to a coding session just because it is available. Constrain source access to approved reads and run extracts in the protected environment. CLI goals and Crew review do not grant permissions.

When a private run fails, reproduce the behavior from scratch with invented data if company policy permits sharing that example. Example: two invented aircraft need the same inspector, one lacks receipt evidence and the qualification expires halfway through the other inspection. Specify what must be blocked and why. Leave out actual times, amounts, site details, identifiers and query text. Require review before any external transfer. Re-run the fix against the original private failure internally.

## Follow-on work

- After a trustworthy cut, exercise consecutive changes including a correction, a deletion, an absence, a new repair, a delayed arrival and an early receipt. Use the previous accepted plan as context. Intraday observations do not authorize replanning or dispatch.
- Measure full-volume cut-to-display separately from solver quality. Profile the time spent preparing SQL input, validating, scheduling and publishing. Prove any reuse against a fresh full reconstruction. Keep workload, scope and checks constant. Full horizon remains essential.
- Calibrate duration, inspection waits, rework arrivals and receipt uncertainty on earlier periods. Freeze the model before evaluation. Reserve later periods for evaluation. Use uncertainty scenarios as offline sensitivity tests unless policy changes.
- Only after operational review, actual identity and recovery tests and the repository's release gates should anyone consider a limited pilot. Do not promote synthetic evidence to live verification.

## Tool references

[Kiro specs](https://kiro.dev/docs/specs/feature-specs/requirements-first/) · [Requirements analysis](https://kiro.dev/docs/specs/analyze-requirements/) · [Steering](https://kiro.dev/docs/steering/) · [CLI goals](https://kiro.dev/docs/cli/chat/goal/) · [Crew Task Runner](https://kiro.dev/docs/crew/features/task-runner/) · [Kiro models](https://kiro.dev/docs/models/available-models/) · [Codex model settings](https://developers.openai.com/codex/models/)
