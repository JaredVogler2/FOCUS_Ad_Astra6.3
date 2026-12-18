# FOCUS | Independent synthetic acceptance tests

## Goal

Build a small synthetic challenge suite around the current FOCUS implementation. Work only in an isolated, clean, synthetic test checkout with database access, secrets, private context, deployment and external communications disabled. Follow AGENTS.md and read current progress, stage status, decisions, constraint catalog and applicable corrections. Do not restart scaffolding. Keep all tests offline. Never push, publish, merge, provision infrastructure or access real data.

## Steps

First inventory existing acceptance cases and assign disjoint test paths. Reuse fixtures when they already test a behavior. Run these three independent investigations in parallel where possible.

1. **Time and evidence.** A kit arrives before cutoff but is recorded after cutoff. A correction is backdated. A plan is replayed after both are visible. Verify the earlier result is unchanged and the next cut reflects valid information. Separate the expected receipt from proof of receipt.
2. **Feasibility.** Two aircraft compete for one certified inspector. Production is finished on one aircraft but QA is outstanding. Test simultaneous duties, a qualification expiring during the inspection, an unavailable tool, and a successor that tries to use a release from the other aircraft. Require independent rejection or an explicit unresolved state. Check that an allowed zero-lag successor starts exactly at a valid release.
3. **Economic comparison.** Construct small choices with known answers. A high daily rate has slack while a lower rate is about to incur a penalty. Another case trades a cheaper schedule for a protected assignment. Another drops a costly aircraft into the unknown set. Verify correct first differing comparator level, late minutes at the grace boundary, exact arithmetic and preserved identities. Use independent hand calculations for expected outcomes.

Then integrate once. Do not modify solver, policy, validators or shared fixtures. One integrator updates evidence and required progress records. If a defect is found, preserve the minimal reproducer and report it. Do not weaken expected results to make a test pass.

## Acceptance criteria

Each case cites a rule and states expected and observed outcomes. Include at least one valid and one invalid control per investigation. Report which mutations the validator actually detects and which cannot be represented. Include repeatable commands, proof of execution, skipped checks and any pre-existing failures. No automatic release or merge. A separate reviewer must be able to rerun the suite from a clean checkout.
