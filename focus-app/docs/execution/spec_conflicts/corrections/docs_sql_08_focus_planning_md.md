# Corrections involving or referring to `docs/sql/08_focus_planning.md` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`docs/sql/08_focus_planning.md`](../../../../../docs/sql/08_focus_planning.md). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [P15-22](../detail/P15.md#p15-22) | final judgment | schema/tables/08_focus_planning.yaml line 26: 'Deterministic search seed (policy search.seed).' -> 'Deterministic search seed (policy optimizer.seed).'; then run python tools/schema_tool.py generate (regenerates sql/ddl/08_focus_planning.sql and docs/sql/08_focus_planning.md; never hand-edit them). |
| 152 | [X-RC-15](../detail/X-RC.md#x-rc-15) | final judgment, reconciled | schema/tables/08_focus_planning.yaml line 116: 'Stable violation code, e.g. PERSON_OVERLAP, CERT_EXPIRES_DURING_WORK, ACTIVATION_CAP_EXCEEDED.' -> 'Stable violation code, e.g. PERSON_OVERLAP, ACTIVATION_CAP, or on a DISPATCH receipt CERT_EXPIRES_DURING_WORK.'; then run python tools/schema_tool.py generate (docs/sql/08_focus_planning.md line 152 and sql/ddl/08_focus_planning.sql line 155 follow). This is the only edit of line 116 (R07b-01 makes none). No change to prompts/18 or prompts/19. |
