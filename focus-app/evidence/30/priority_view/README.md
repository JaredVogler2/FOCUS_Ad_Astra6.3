# One grade and a way to investigate missed priorities

[Desktop](review-1280.png) · [Phone](review-390.png) · [Browser results](browser.json) · [Changes across shifts](../binding_next/README.md)

**What does an A tell a manager?** In this synthetic shift, PROD-A received two jobs worth 100 standard person-minutes each. The team finished W-001 and a different eligible job, W-003. W-002 was a MUST on the shift plan. It remained unfinished without a recorded reason.

| Work measured | Result |
| --- | ---: |
| Verified output, including credited extra work | 200 / 200 minutes |
| Adherence to the accepted plan | 100 / 200 minutes |
| Demonstration score with no sequence deduction | 80 × 1 + 20 × 0.5 = **90.0 (A)** |
| Unexplained MUST work | 100 minutes |

Open **Performance over time** and select **Review unexplained MUST misses**. The server finds the job and aircraft only when the same frozen unit was MUST, was missed and has no reason recorded. The job history includes other attempts during the selected dates. Filtering to W-002 leaves the score and date range unchanged. A link from management carries the production day shown on that screen.

The overlap shown here is an upper bound. FOCUS compares eligible extra work and unexplained MUST minutes inside each team and shift before summing. It cannot tell whether a part was missing or the mechanic could have done either task. Check blockers and corrections before attributing a cause. Missing coverage still suppresses the period grade. The warning does not change the grading policy, award dollars saved or issue individual grades.

The [controlled example](../../../tests/ui/test_pooled.py) uses the real credit, evaluation, history and HTTP code with synthetic reporting records. It is separate from the [SQL publication trial](../stage_sql/README.md). Chromium selected only W-002 on both layouts. All six checks at 390, 820 and 1280 pixels showed the same facts without detected overflow, contrast failures or browser errors.

From the application directory with verification dependencies and Chromium installed, run the following commands. Capture regenerates the two screenshots.

```sh
python -m evidence.30.priority_view.capture > /tmp/priority-browser.json
python -m pytest -q tests/ui/test_pooled.py tests/ui/test_management_views.py tests/integration/test_performance_rollup.py tests/unit/test_grade_plan_binding.py
```
