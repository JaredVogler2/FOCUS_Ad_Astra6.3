# First and repeated quarter reads in SQL Server

A signed-in business-unit manager requested a daily series and one pooled grade for a quarter. The median first request fell from **5.072 s to 3.354 s** across five alternating pairs, a **33.9% reduction**. All five summary requests returned exactly the same data as their full-read controls. The median repeated request was 66 ms. First reads still exceed the proposed two-second target for an entire visible screen.

| Duration in seconds | First read, full | First read, narrower | Repeat, full | Repeat, narrower |
| --- | ---: | ---: | ---: | ---: |
| Minimum | 4.871 | 3.173 | 0.052 | 0.057 |
| Median | 5.072 | 3.354 | 0.059 | 0.066 |
| Maximum | 7.743 | 3.586 | 0.093 | 0.098 |

[Results and response hashes](receipt.json) · [Comparison](compare.py) · [Query and strict reader](../../../focus/data/performance_store.py) · [Browser timings on a smaller fixture](../dashboard_speed/README.md)

## What changed

The period query streams the exact components, evaluation, ownership, day, shift and diagnostics required to pool a grade. It leaves out fields used only by individual shift views. The service binds the typed decoder once per request and checks each immutable payload against its digest, scope, team, shift, revision and exact projected components. It still checks canonical wire spelling and record invariants. [Mutation tests](../../../tests/unit/test_dashboard_summary.py) exercise damaged, resealed, noncanonical and mismatched inputs. The same Python scoring function combines exact minutes for both paths. The evidence and freeze paths retain their full readers.

## Workload and limits

The [quarter driver](../grade_sql/compare.py) creates 8,280 synthetic team-shifts across 30 teams, five superintendents, all three shifts and 92 production days. The v2 demonstration pools 2,235,114 earned minutes against 2,980,260 planned, giving 75.0. A correction moved a single shift from 75.1 to 71.7, changed the revision and produced a lead's authorized team quarter of 74.6. Requests for another team returned HTTP 403. No plan was recomputed.

One local disposable SQL Server 2022 instance, restricted reader role, fresh Flask application cache per variant, same already seeded database. Each sample spans the signed-in API request through the serialized response. The 372 s of setup is separate. SQL and OS caches may be warm. The job query is measured separately and excluded from the grade timing. This run used the original job stream before the separate SQL page change. The [earlier run](../grade_sql/README.md) on a different session took 3.783 s on first open. Compare within the same experiment. These are small synthetic evaluations without full manufacturing diagnostics or concurrent production traffic. There is no browser or workplace network in this measurement.

Run from the application directory with the locked environment active and an unused output location.

```sh
bash evidence/30/dashboard_sql/run.sh /tmp/focus-period-pairs
python -m pytest -q evidence/30/dashboard_sql tests/unit/test_dashboard_summary.py
```
