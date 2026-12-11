# Corrections proposed for `sql/programmability/07_workforce_eligibility.sql` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/programmability/07_workforce_eligibility.sql`](../../../../../sql/programmability/07_workforce_eligibility.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [Q07-08](../detail/Q07.md#q07-08) | final judgment | docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md lines 412-413: 'and SQL (`CK_SnapshotPoolMember_Basis`).' -> 'and SQL for members labelled SYNTHETIC (`CK_SnapshotPoolMember_Basis`; the person-level test is the writer's and V5's).'; line 534: '`CK_SnapshotPoolMember_Basis` (synthetic never executable)' -> '`CK_SnapshotPoolMember_Basis` (SYNTHETIC-labelled members never executable)'. Optional hardening an engineer may add without the owner: sql/programmability/07_workforce_eligibility.sql vRoleSlotCoverage, join focus.SnapshotPerson pe and add 'AND pe.IsSynthetic = 0' to the ExecutableWhole count (line 361). |
| — | [WB-09](../detail/WB.md#wb-09) | third reading | docs/reference/03_POLICY_REGISTRY.md l.145 consumer cell: '`queries/workforce/infer_mechanic_teams.sql`' -> '`sql/programmability/07_workforce_eligibility.sql` (`focus.usp_InferMechanicTeams` `@WindowDays`)'; l.147: '`queries/workforce/infer_mechanic_teams.sql`' -> '`sql/programmability/07_workforce_eligibility.sql` (fixed team-name order; any other value refused at policy load, R07.5)'. |
