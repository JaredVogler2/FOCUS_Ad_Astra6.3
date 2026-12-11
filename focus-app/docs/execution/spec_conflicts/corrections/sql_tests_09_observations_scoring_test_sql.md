# Corrections proposed for `sql/tests/09_observations_scoring_test.sql` (5)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/tests/09_observations_scoring_test.sql`](../../../../../sql/tests/09_observations_scoring_test.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [Q05-02](../detail/Q05.md#q05-02) | final judgment | docs/reference/13_ACCEPTANCE_CATALOG.md line 237: 'a second supersession of the same decision or claim is refused.' -> 'a second supersession of the same decision is refused (51529).' (Not required by any higher source, but available if a single line of claim revisions is wanted later: schema/tables/11_focus_observations.yaml DisruptionClaim, add 'IX_DisruptionClaim_SupersededOnce: {cols: [SupersedesClaimId], unique: true, where: "SupersedesClaimId IS NOT NULL"}', regenerate, and add a refusal case to sql/tests/09_observations_scoring_test.sql.) |
| — | [Q05-13](../detail/Q05.md#q05-13) | second reader | sql/tests/09_observations_scoring_test.sql: add cases expecting 51524 (PLAN_CHURN claim with @ReviewTrack = 'STANDARD'), 51527 (APPROVED SAME_TEAM_PREDECESSOR unit with @IsException = 0), 51529 (second appeal of the same decision), a replay of OBR-1 returning Replayed = 1, and a UTF-16 payload refused with 51514; or narrow docs/reference/13_ACCEPTANCE_CATALOG.md line 231 to the cases actually tested |
| 197 | [Q06-01](../detail/Q06.md#q06-01) | second reader | sql/tests/09_observations_scoring_test.sql lines 197, 208, 218, 226: "grade":"F" -> "grade":"D" and @Grade = 'F' -> @Grade = 'D' |
| 197 | [Y12-13](../detail/Y12.md#y12-13) | second reader | sql/tests/09_observations_scoring_test.sql lines 197, 208 and 218: '"grade":"F"' / '@Grade = ''F''' -> '"grade":"D"' / '@Grade = ''D'''. |
| 208 | [Q05-03](../detail/Q05.md#q05-03) | second reader | sql/tests/09_observations_scoring_test.sql lines 197, 208, 218, 226: '"grade":"F"' -> '"grade":"D"' and "@Grade = 'F'" -> "@Grade = 'D'" |
