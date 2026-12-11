# Corrections proposed for `docs/sql/03_focus_control.md` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`docs/sql/03_focus_control.md`](../../../../../docs/sql/03_focus_control.md). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [Y03-14](../detail/Y03.md#y03-14) | final judgment | schema/tables/03_focus_control.yaml line 232: 'retention: "400 days after delivery"' -> 'retention: forever (D-21)' and delete line 230 'retention_delete: true'; line 83: 'retention: "keep 400 days; never delete a run referenced by a plan, candidate, scenario or evaluation"' -> 'retention: forever (D-21)'; run tools/schema_tool.py generate (trigger and docs/sql/03_focus_control.md follow). docs/reference/03_POLICY_REGISTRY.md lines 204-205: append to both descriptions ' Reserved: no purge exists; rows are kept (D-21).' and change the consumer from `focus/retention.py` to 'none' (hash-neutral); remove the two keys from fixtures/policies/rebuild-v1.json lines 1041-1052 at the next policy revision. (Only if the owner later widens D-21: add kinds OUTBOX and WORKER_RUN to CK_RetentionRun_Kind, purge procedures and the CLI kinds instead.) |
