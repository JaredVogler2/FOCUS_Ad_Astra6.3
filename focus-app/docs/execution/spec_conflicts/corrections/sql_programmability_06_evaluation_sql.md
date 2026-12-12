# Corrections involving or referring to `sql/programmability/06_evaluation.sql` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/programmability/06_evaluation.sql`](../../../../../sql/programmability/06_evaluation.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 208-209 | [Y12-08](../detail/Y12.md#y12-08) | final judgment | sql/programmability/06_evaluation.sql line 208: 'IF @Kind = ''GOAL'' AND @TeamShiftRowJson IS NULL' -> 'IF @Kind = ''GOAL'' AND (@TeamShiftRowJson IS NULL OR @JobOutcomesJson IS NULL)' (an empty record is passed as '[]', which still runs the add-up check). prompts/22_SCORING_AND_ROLLUPS.md line 346: 'sent without its team-shift row' -> 'sent without its team-shift row or its job record'. docs/reference/13_ACCEPTANCE_CATALOG.md line 238 (A126): 'without its `TeamShiftPerformance` row' -> 'without its `TeamShiftPerformance` row or its job record'. |
