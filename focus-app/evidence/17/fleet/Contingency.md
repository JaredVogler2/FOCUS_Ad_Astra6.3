# One qualified replacement kept all eight inspections on schedule

The [mechanic absence trial](mechanic.json) left 42 of 50 aircraft with a known finish. The [positive control](contingency.json) restored all 50. The only change to the synthetic second cut was a new active SKILL certificate record for FX-A2-007, an existing roster member with BASE. The record was available at 14:05 Eastern on October 26, 2026, before the 14:10 cut for the 14:30 shift. Its date of certification was October 26, 2026 and expiry was December 31, 2027.

Both cuts used the same shift-one accepted head, progress on 12 completed jobs and shift-two absence of FX-A2-001. The eight affected jobs each required two mechanics with BASE and SKILL. The absence reduced the number of SKILL holders on this roster from four to three. That permits only one such crew at a time. The new record restored a fourth qualified person, allowing two crews. The seven available roster members and activation ceiling of five stayed unchanged across both second cuts.

| Second cut | Original absence | With qualification evidence |
| --- | ---: | ---: |
| Jobs scheduled / complete / deferred | 700 / 12 / 88 | 788 / 12 / 0 |
| Affected production jobs kept at original start by crew change | 0 | 8 |
| Inspections blocked by production finishing after the protected start | 8 | 0 |
| Dependent jobs deferred | 80 | 0 |
| Known aircraft finishes | 42 | 50 |
| Violations / required skips across 11 current checks | 0 / 0 | 0 / 0 |

FX-A2-007 and FX-A2-002 covered all eight jobs at their original starts. Two additional assignment segments across breaks were merged into their respective phases during commitment matching. In total, 230 defended commitments were kept and eight changed crew. All 950 later hints retained their times and crews. The 1,402 assignments had no per-worker overlap. The full-fleet late cost matched the first cut at 460,681,975/198 cents ($23,266.77 displayed). The original absence subtotal omits eight unknowns and cannot establish savings.

The first cut through final validation took 21.547 seconds, recording its fixture head took 0.898 seconds and the second cut through validation took 19.387 seconds. Concurrent tests were running. These are observations from 800 synthetic jobs, excluding publication and display. This test prevents the missed inspection by protecting its predecessor. An already unsafe inspection remains unassigned under the current rules.

Run from the application directory. The script verifies the prior source, snapshot, decision, accepted head and progress against the original trial. Timing and timing-dependent hashes vary.

```sh
. .venv/bin/activate
python -m evidence.17.fleet.contingency > /tmp/contingency.json
```
