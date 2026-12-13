# Retained experiment on transfers within a shift

**Decision: keep the existing scheduler ledger.** The trial recalculated only transfers incident to a new booking in a single gap between two fixed duties. It replayed all work on uncertain inputs. The ledger still checked the complete regular and overtime budget. The measured [implementation](trial.diff) is kept here solely to reproduce the experiment.

The two synthetic aircraft share one team. Both use the full workload of 7,500 jobs per line. For each purpose the [driver](compare.py) runs the existing [paired decoder harness](../placement/compare.py) on a Git archive of `c81bb15`. Only the ledger implementation varies. [Three timing pairs and a profiled comparison](results.json) checked exact decisions, crew choices, bookings, duties, deferrals, rejection reasons and the number of attempted phases. The driver stops at the neutral decoder, before economic improvements or publication.

| Purpose | Crew probes per variant | Full shift derivations before / trial | Median CPU before / trial | Median elapsed before / trial |
| --- | ---: | ---: | ---: | ---: |
| Executable | 9,121 | 1,401 / 228 | 2.612 / 2.726 s | 2.636 / 2.728 s |
| Forecast | 17,629 | 13,140 / 1,455 | 5.943 / 7.456 s | 5.947 / 7.504 s |

All decisions matched. Fewer complete walks did not translate to a CPU gain. Each forecast pair was slower. The 14 additional [mixed-shift regression tests](../../../tests/unit/test_mixed_duty_insert.py) remain applicable to future implementations. They cover multi-line insertions, moved walks, split tasks, cross-shift reservations, locks, changes to windows and travel rules, removal and rollback.

Run from `focus-app` with local Git history and the verification environment.

```sh
PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/mixed_shift/compare.py
.venv/bin/python -m pytest -q tests/unit/test_mixed_duty_insert.py
```
