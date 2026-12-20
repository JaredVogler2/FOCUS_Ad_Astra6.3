# FOCUS starter kit for Kiro and Codex

## Choose your field guide

| Environment | Setup and copyable prompts | Printable guide |
| --- | --- | --- |
| AWS GovCloud (US) | [GovCloud guide](guides/FOCUS-Kiro-GovCloud.md) | [PDF](guides/FOCUS-Kiro-GovCloud.pdf) |
| General Kiro installation | [Kiro and Codex guide](guides/FOCUS-Kiro-Codex.md) | [PDF](guides/FOCUS-Kiro-Codex.pdf) |

Start with a read-only Crew review of the dashboard. The guides then cover Kiro IDE specifications, CLI verification, internal discovery and a separate Codex performance experiment. In GovCloud, use your approved work profile and choose a supported model explicitly.

[First engineering cycle](START.md) · [Download the complete starter kit](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/raw/refs/heads/main/starter-kit/FOCUS-starter-kit.zip)

The ZIP includes both guides in both formats, the engineering briefs, the review scorecard and both 12-prompt performance series. Use the [repository](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3) for application files and evidence referenced outside the kit.

## Performance and engineering prompts

[Review the 10× performance backlog](performance-10x/README.md) for 12 prompts covering the first data pull through the signed-in lead and manager displays.

[Open the 12 implementation prompts](performance-10x/implementation/README.md) to build and benchmark the proposed changes one at a time.

Use the [Kiro GovCloud handoff](kiro/05-govcloud-handoff.md) for Oracle and Teradata mapping, the private replay and the owners of live approvals. Apply the 900-second target to a normal pre-shift cycle. Record initial snapshot, exceptional recovery and delivery forecast times separately.

Run the synthetic optimizer experiment and internal data discovery in parallel. Keep company data and private results in the approved internal environment.

| Tool | Brief |
| --- | --- |
| Kiro IDE | [Assess whether one past shift can be reconstructed](kiro/01-discovery.md) |
| Kiro IDE | [Review read-only Oracle sources and design the extraction benchmark](kiro/04-oracle-technical-review.md) |
| Kiro CLI | [Replay that shift offline](kiro/02-replay.md) |
| Kiro Crew | [Test constraints with synthetic cases](kiro/03-crew-tests.md) |
| Codex | [Compare schedules on fleet-wide late-delivery cost](codex/01-economic-goal.md) |
| Codex · Astra | [Search for better scheduling algorithms](codex/02-algorithm-discovery.md) |
| Codex · Astra | [Prove faster runtime, deterministic replay and constraint compliance](codex/03-deterministic-replay.md) |

## Explore different schedules

Use this goal from the repository root for an offline research cycle. A replacement must run [measurably faster than current FOCUS](codex/03-deterministic-replay.md#prove-the-method-runs-faster) and repeat its own decisions exactly. Cross-algorithm comparisons allow different assignments when all constraints and protections hold.

```text
/goal Follow starter-kit/codex/02-algorithm-discovery.md and 03-deterministic-replay.md in the same folder. Research improved scheduling methods, test the most promising approach on synthetic FOCUS cuts, and independently verify feasibility, exact fleet economics and deterministic replay. Return a replacement only if it is measurably faster than the configured incumbent on matched held-out runs without worse economic results or weaker protections. If none qualifies, retain the incumbent and report why. Keep production defaults unchanged.
```

## Compare one economic proposal

From the repository root, use this Codex goal.

```text
/goal Execute starter-kit/codex/01-economic-goal.md against the current FOCUS checkout. Apply the mandatory speed and replay checks in starter-kit/codex/03-deterministic-replay.md. Stop after one benchmarked proposal and evidence for review.
```

Use the [comparison scorecard](REVIEW.md) to review the results.
