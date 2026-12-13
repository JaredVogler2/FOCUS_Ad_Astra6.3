# Synthetic certificate checks

Two fresh sequential CPython 3.12.14 processes on Linux x86_64 used hash seeds 0 and 1. Each built 9,900 holdings for 990 people and evaluated 375,050 distinct person and interval combinations. The check count equals 50 lines × 7,501 tasks. One candidate was tested per call.

| Run | Generate inputs (s) | Build index and holdings (s) | Holdings/s | Check bundles (s) | Checks/s | Peak RSS (MiB) |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 0.069 | 0.387 | 25,592 | 2.645 | 141,796 | 42.4 |
| 2 | 0.059 | 0.317 | 31,189 | 2.530 | 148,220 | 42.6 |

## Outcomes in each run

| Decision | Calls |
| --- | --- |
| `CERT_BUNDLE_HELD` | 191,662 |
| `CERT_BUNDLE_NOT_HELD` | 183,388 |

Both runs produced 15 distinct explanations and the same SHA-256 of ordered decision codes and explanations, `c7112d41c190e4568c6663e5c93788c92733a51a63d1bc67860c800f7dbfc70d`.

## Scope

Generation includes the policy, inputs, captured row hash and ten bundles. Setup includes 2,970 events yielding 990 open and 990 closed revocations, site-local certificate dates, evidence references and construction of a fresh `Eligibility` with a `HoldingIndex`. Each person has ten codes. Cases include a future start, inclusive expiry, perpetual validity, suspended and unknown statuses, and one missing expiry per person.

Every bundle requires a specific code plus either of two other codes. The same person's start advances by 335 minutes on each pass. Durations range from 30 to 270 minutes. Timing includes generating intervals, calling `check_bundle`, tallying outcomes and hashing results. Peak RSS includes the interpreter, imports, live inputs, index and decision cache.

This isolates individual certificate decisions. It excludes the full job census, crew search, scheduling, SQL transfer, validation and publication. The real candidate count per task remains unmeasured.

## Reproduce from focus-app

```sh
python -m evidence.08.holding_scale > evidence/08/HOLDING_SCALE.md
```
