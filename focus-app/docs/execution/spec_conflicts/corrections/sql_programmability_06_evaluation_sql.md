# Corrections proposed for `sql/programmability/06_evaluation.sql` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/programmability/06_evaluation.sql`](../../../../../sql/programmability/06_evaluation.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 114 | [Q06-03](../detail/Q06.md#q06-03) | second reader | sql/programmability/06_evaluation.sql line 208: 'IF @Kind = 'GOAL' AND @TeamShiftRowJson IS NULL' -> 'IF @Kind = 'GOAL' AND (@TeamShiftRowJson IS NULL OR @JobOutcomesJson IS NULL)'; prompts/22_SCORING_AND_ROLLUPS.md line 346: 'a new GOAL revision sent without its team-shift row' -> 'a new GOAL revision sent without its team-shift row or job record' (an empty array is a valid record). |
| 208-209 | [Y12-08](../detail/Y12.md#y12-08) | second reader | sql/programmability/06_evaluation.sql line 208: 'IF @Kind = ''GOAL'' AND @TeamShiftRowJson IS NULL' -> 'IF @Kind = ''GOAL'' AND (@TeamShiftRowJson IS NULL OR @JobOutcomesJson IS NULL)' (callers pass '[]' for an empty record). |
