# One grade for the applied period

[Team example](team-1280.png) · [Phone](team-390.png) · [Withheld business unit](withheld-1280.png) · [Browser checks](browser.json)

The authorized **Performance Over Time** page shows one pooled grade beside the applied scope, production dates and shift. The server combines exact amounts across evaluated team-shifts and applies the existing policy once. Job filters change only the job list and its totals. Expand the grading inputs, excused minutes, ownership notes or comparisons for evidence. Partial results stay separate and require an explicit selection.

The signed synthetic fixture has one evaluated PROD-A shift in the selected October–December 2026 window. Of 730 planned standard person-minutes, a reviewed late part excused 240. Of the remaining 490, the team completed 240 on plan and missed 250. The server returned **49.0, demonstration grade F**. The originating team was unattributed. The cause and team tables describe the same 240 excused minutes. Counting both would double the relief.

For the business unit, missing sequence evidence left one of three team-shifts unscored. The overall grade stayed unknown. The separate **40.0** partial result is available only by expanding the incomplete coverage. A second controlled browser test uses two teams reporting 200 of 400 and 100 of 100 on different production dates. Their superintendent sees **60.0** for the inclusive range. Adding a shift with incomplete coverage withholds the result. Open shifts remain pending, and a neutral shift has no grade.

The capture uses the loopback Flask app, authenticated manager persona, stored synthetic results, system Chromium, two layouts and four viewport widths. The script checks the grade against the server response, tests contrast and overflow, and compares facts across layouts. The screens make no live labor-policy claim. Existing server access, period limits (400 days for custom dates) and revision checks still apply. The offline economic experiments remain separate.

From the application directory, with Chromium and the project test environment installed, run

```sh
.venv/bin/python -B -m evidence.30.grade_view.capture > /tmp/grade-view.json
cmp /tmp/grade-view.json evidence/30/grade_view/browser.json
.venv/bin/python -B -m pytest -q tests/ui/test_pooled.py tests/ui/test_states.py tests/ui/test_shift_performance.py \
  tests/ui/test_shell.py::test_performance_drilldown tests/ui/test_shell.py::test_lead_performance_mobile \
  tests/ui/test_shell.py::test_mixed_performance_revisions_are_never_combined tests/ui/test_shell.py::test_open_shift_has_no_period_grade
```

The capture writes the three screenshots beside this file. A different browser version can change the receipt.
