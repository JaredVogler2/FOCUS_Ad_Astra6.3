# Corrections proposed for `sql/programmability/05_observations.sql` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/programmability/05_observations.sql`](../../../../../sql/programmability/05_observations.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [Q05-12](../detail/Q05.md#q05-12) | second reader | sql/programmability/05_observations.sql after line 322: add 'IF NOT EXISTS (SELECT 1 FROM focus.FrozenGoal WHERE GoalId = @GoalId AND Team = @GoalTeam) THROW 51515, ''GOAL_TEAM_MISMATCH: GoalTeam must be the team of the claimed goal'', 1;' (with a test case; check 51515 is unused) |
| 315 | [P21-03](../detail/P21.md#p21-03) | final judgment | prompts/21_OBSERVATIONS_AND_EXCUSALS.md line 156: '# usp_Append* / usp_Record*; duplicates counted; conflicts quarantined' -> '# usp_Append* return duplicates and conflicts (quarantine the conflicts); before each usp_Record* compare the stored ContentSha: equal = duplicate, different = quarantine REVISION_CONTENT_CONFLICT and do not call'. Lines 287-288: after '(sha mismatch, broken invariants)' add ', including 51510/51520/51530 reaching the caller (the evaluator must have quarantined that conflict before the call)'. |
