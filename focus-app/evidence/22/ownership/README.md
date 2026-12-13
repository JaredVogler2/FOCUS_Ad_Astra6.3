# Shift ownership and physical position

This isolated [replay](replay.py) exercises part of the [role dashboard design](../../../docs/execution/ROLE_DASHBOARDS.md) on two synthetic Stage 22 evaluations. It reads verified unit evidence for the first shift of 26 October 2026 at the 20:00 UTC evidence cutoff. Only the [organization and phase assignments](assignments.json) are added for this experiment. They are invented. The application, database and dashboard have no new grants or ownership rules. All scores use the unapproved demonstration policy and describe groups only.

## Reading the results

The [receipt](receipt.json) keeps the samples separate. All effort values are standard person-minutes. The six-aircraft sample covers 17 units on three lines.

| Position | Frozen | Issued | Excused | Expected | Credited | Demo score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| P0 | 480 | 480 | 240 | 240 | 240 | 100.0 |
| P1 | 70 | 250 | 0 | 250 | 0 | 0.0 |
| P2 | 224 | 224 | 0 | 224 | 0 | Withheld |
| P3 | 294 | 294 | 0 | 294 | 2 | Withheld |
| Building A | 1,068 | 1,248 | 240 | 1,008 | 242 | Withheld |

PROD-A spans P0 and P1. Its 240 credited minutes across 490 expected reproduce the stored 49.0. On line 1303 the single job DEMO-1303-ROOT3 spans manufacturing and QA. Four units totaling 120 minutes belong to P2 and six totaling 190 belong to P3. The two sequence entries concern separate segments of the same phase on P3. Their classification remains unknown. The charge is unknown on P3 and known zero on P2. Because PROD-B participates in both positions, this demonstration conservatively withholds both scores and the combined score. QA retains its known 0.0.

The 50-aircraft sample covers only PROD-B's 14 units on 12 lines. Two phases have two segments each. Every position has 312 credited minutes, totaling 1,248 with a demonstration score of 100.0. This result applies only to the indicated team and shift. Neither sample has off-plan work or a confirmed positive sequence charge. Those cases remain outside the demonstrated evidence.

## What the replay checks

- Assignment intervals include the start and exclude the end. The team grant must cover the full synthetic membership before the fixture opens. A one-team grant fails the three-team request. A missing or cross-building owner also blocks the request. This is a local test of a proposed scope rule. Server authorization remains separate.
- The 10:00 UTC shift start fixes each team's building and management group and each phase's position. At 12:00 UTC, PROD-B transfers from Assembly in A to Completion in B. One phase per sample also changes position. The receipt shows both assignments, preserving the shift-start attribution.
- Within the fixed demo site and program, a phase uses aircraft line, job reference, phase kind and ordinal. Each earning unit joins exactly once by its distinct unit ID. The replay looks up sequence entries on that unit. Unmapped phases remain visible as `UNASSIGNED`. Removing the moved phase keeps 80 issued minutes in the six-aircraft sample and 104 in the 50-aircraft sample. The building remains unchanged. Every position score is withheld while mapping is incomplete.
- [score.py](../../../focus/performance/score.py) computes the components, exact pools, coverage and scores. The replay reconciles every team with its stored result and both independent partitions with the canonical aggregate before returning a position result. In the receipt, B0, B, E, D and Cp denote frozen, issued, excused, expected and credited work. U and Uc are total and eligible off-plan work. O is the sequence charge. A null retains an unknown. The reader rejects expired detail, unexpected membership, overlapping assignments, policy mismatches and changed evaluation revisions.
- The proof is bounded to the two named samples, at most three team evaluations each and 32 work records and sequence entries per team. It reads fixture data locally. It provides no timing or production scalability evidence.

## Reproduce

From the application directory, run the tests using the saved receipt and the independently exported [six](../dashboard-six.json) and [50](../dashboard-fleet.json) team results.

```sh
.venv/bin/python -m pytest -q evidence/22/ownership/test_ownership.py
```

For a read-only replay set `SIX_RUNTIME` and `FLEET_RUNTIME` to the existing evaluated fixture roots. To rebuild in disposable directories, supply a pristine Stage 20 fixture with its cold receipt or omit all paths for a fresh synthetic run. Each command below compares the generated receipt with the saved one. Omit `--check` to refresh the receipt.

```sh
.venv/bin/python -m evidence.22.ownership.replay --six "$SIX_RUNTIME" --fleet "$FLEET_RUNTIME" --check
.venv/bin/python -m evidence.22.ownership.replay --copy-plan "$PRISTINE_FLEET" --check
.venv/bin/python -m evidence.22.ownership.replay --check
```
