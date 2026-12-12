# Corrections involving or referring to `sql/tests/11_duration_parity_test.sql` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/tests/11_duration_parity_test.sql`](../../../../../sql/tests/11_duration_parity_test.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [Q07-02](../detail/Q07.md#q07-02) | final judgment | sql/programmability/11_durations.sql 26-31: 'PARTITION BY SnapshotId, GroupLevel, ReworkClass, Team, MinorModel, Crew' -> 'PARTITION BY SnapshotId, GroupLevel, ReworkClass, CAST(Team AS varbinary(160)), CAST(MinorModel AS varbinary(10)), Crew' (six occurrences); lines 67-68: 'V.Team = S.Team' -> 'CAST(V.Team AS varbinary(160)) = CAST(S.Team AS varbinary(160))' and 'V.MinorModel = S.MinorModel' -> 'CAST(V.MinorModel AS varbinary(10)) = CAST(S.MinorModel AS varbinary(10))'; add a case-variant team to sql/tests/11_duration_parity_test.sql; mirror any copy of the view text in prompts/09_DURATIONS_AND_CREW_DEMAND.md section 4.4; re-run tools/verify_sql_server.sh. |
| 51 | [Q07-03](../detail/Q07.md#q07-03) | third reading | sql/tests/07_eligibility_test.sql line 10: 'Ids use the digit 7 so they never collide with other test files.' -> 'Ids use the digit 7.' (alternative: renumber the four THROWs in sql/tests/11_duration_parity_test.sql lines 51, 72, 78, 81 to an unused range) |
