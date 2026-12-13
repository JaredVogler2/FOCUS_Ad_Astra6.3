# When production has finished and inspection is still open

The [third-shift projection](../17/fleet/handoff.json) asked what a later capture would need if work followed the shift 2 candidate. It does **not** establish any actual completion. In the inspector-absence scenario seven jobs would be waiting for final inspection and one would be undergoing inspection. The mechanic-absence scenario has two waiting and one underway.

For both projections the active inspection on line 1350, job B-9-00001, was planned for 02:00–02:45 UTC. At the simulated observation time of 02:35 its planned interval had ten minutes left. Five minutes would still be left at the 02:40 cut. The 03:00 shift start cannot prove the inspector finished or released the job.

## Current behavior and limitation

The [progress contract](../../schema/tables/02_landing_supplemental_feeds.yaml) and [duration rules](../../../prompts/09_DURATIONS_AND_CREW_DEMAND.md) require positive remaining production minutes for an in-progress job. The [source guide](../../../docs/reference/09_DATA_SOURCES.md) distinguishes required buyoffs, locked duty and evidence used for subsequent evaluation. A count of inspections required supplies no completion times. Reserving the inspector's duty establishes availability only.

Keep the job unresolved while this evidence is unavailable. Do not mark the job complete, add a fictional production minute, grant performance credit from the plan, or dispatch a successor against a projected release. The admission rules already reject nonpositive remaining production. Neither of the prior scenarios ran a third scheduling cycle.

## Next source extension

1. Preserve the line number, job, work phase, required inspection branch, ordinal, observed and effective timestamps, revision, evidence reference and void or revocation state. Distinguish verified work completion from whole-job release.
2. For each inspection establish whether it is waiting, active, complete, blocked or reopened. Require time and effort still needed for active inspections, qualified inspector identity, any retained crew and locked intervals. Confirm that facts were observed before the cut.
3. Keep completed work as an anchor. Build assignments only for unfinished phases. Require all current buyoff branches and predecessor releases before downstream work begins. Preserve the prior plan and avoid earning the same work twice.
4. Exercise rechecks after lateness, missing evidence and revocation on the 50-aircraft trial, including a job with simultaneous mandatory branches. Verify commitment outcomes, workload conservation, release dates, delivery costs and actual performance credit.

This describes a proposed addition to the input contract. A production feed and its business authority remain unverified.
