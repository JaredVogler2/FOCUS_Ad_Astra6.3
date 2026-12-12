# Corrections involving or referring to `sql/programmability/01_append_only_triggers.sql` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/programmability/01_append_only_triggers.sql`](../../../../../sql/programmability/01_append_only_triggers.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 36 | [Y03-15](../detail/Y03.md#y03-15) | final judgment | schema/tables/03_focus_control.yaml line 251: 'Trigger TR_Outbox_AppendOnly rejects DELETE and any UPDATE other than setting DeliveredAtUtc/DeliveredBy from NULL (error 51010).' -> 'Trigger TR_Outbox_Immutable rejects DELETE and any UPDATE other than setting DeliveredAtUtc/DeliveredBy from NULL (error 51010).' Do not add a purge exception. Together with the correction already ruled under Y03-14 (delete line 230 'retention_delete: true'; line 232 retention -> forever), run python tools/schema_tool.py generate: the generated trigger then rejects every DELETE and docs/sql/03_focus_control.md lines 293 and 297 agree. |
| 90 | [T01-04](../detail/T01.md#t01-04) | third reading | schema/focus_schema.yaml lines 4-8: add line '# sql/programmability/01_append_only_triggers.sql, 90_roles_and_grants.sql lifecycle triggers and grants' after line 7, and 'Hand-written views, procedures, triggers and grants live in' -> 'Hand-written views and procedures live in' |
