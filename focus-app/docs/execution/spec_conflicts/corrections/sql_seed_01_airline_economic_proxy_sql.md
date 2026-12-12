# Corrections involving or referring to `sql/seed/01_airline_economic_proxy.sql` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/seed/01_airline_economic_proxy.sql`](../../../../../sql/seed/01_airline_economic_proxy.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 237 | [Q12-05](../detail/Q12.md#q12-05) | final judgment | sql/programmability/12_economics.sql line 150: remove the parameter '@ActivatedBy nvarchar(128),'; line 180: '@ActivatedBy' -> 'ORIGINAL_LOGIN()'. tools/economics_seed.py line 191: remove ", @ActivatedBy = N'tools/economics_seed.py'" and regenerate sql/seed/01_airline_economic_proxy.sql (line 237); adjust any sql/tests call that passes @ActivatedBy; re-run tools/verify_sql_server.sh. schema/tables/07_focus_snapshot_economics.yaml line 258: 'Activating principal.' -> 'Activating principal (ORIGINAL_LOGIN() of the caller, as LoadedBy).' |
