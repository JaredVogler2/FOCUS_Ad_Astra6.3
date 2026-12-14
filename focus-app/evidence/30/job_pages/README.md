# Finding a job behind a period grade

In **Performance over time**, select an authorized scope and date range. Under **Jobs behind the result**, choose an outcome such as **Unexplained MUST misses**. Use **Next jobs** and **Previous jobs** to move through the matching job and aircraft pairs. Sorting applies to the current page. Changing the scope, range or outcome starts again at page one.

The score uses the entire period. Filtering selects job groups with at least one matching unit, then retains every outcome for those groups so the minutes reconcile. The priority, miss and missing explanation must all belong to the same frozen unit. When coverage is incomplete the screen identifies observed groups and withholds unknown totals. Summary and detail must agree on the revision within one view. A later request sees current history, so a correction between pages can move a group.

[Workload](compare.py) · [Measurements](receipt.json) · [Recomputed expected pages](test_job_page_scale.py) · [Browser tests](../../../tests/ui/test_pooled.py)

## Synthetic stream of 375,000 job and aircraft pairs

| Outcome | Page | Matched pairs | Displayed pairs | Seconds |
| --- | ---: | ---: | ---: | ---: |
| All | 1 | 375,000 | 50 | 2.819 |
| All | 7,500 | 375,000 | 50 | 2.937 |
| Unexplained MUST | 1 | 18,750 | 50 | 2.329 |
| Unexplained MUST | 375 | 18,750 | 50 | 2.274 |
| Unexplained MUST | 376 | 18,750 | 0 | 2.580 |

One Linux process peaked at 28,816 KiB resident across the five reads. Each read generated 7,500 work numbers for each of 50 aircraft in order and passed them through the application's streaming aggregation. Each pair had one 60-minute record. One in ten was missed and half of the misses were MUST. The driver checked page identities and full totals, including 37,500 misses. Multi-attempt groups have separate [integration coverage](../../../tests/integration/test_performance_rollup.py). Chromium checked navigation, filters and the whole-period grade on a smaller stored history.

This measures one pass per case including data generation. The reader retains detail for the page and still scans the selected history to obtain totals. SQL retrieval, access control, browser time and stored revision checks are outside this measurement. See [quarter history](../grade_sql/README.md) for separate SQL results. Neither measurement establishes a production latency or memory bound.

## Reproduce

From the application directory in the verification environment, run

```sh
nice -n 10 python -B -m evidence.30.job_pages.compare > /tmp/focus-job-pages.json
python -m pytest -q evidence/30/job_pages tests/integration/test_performance_rollup.py tests/integration/test_api_pagination.py tests/ui/test_pooled.py
```
