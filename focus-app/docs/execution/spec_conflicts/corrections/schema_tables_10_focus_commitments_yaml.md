# Corrections involving or referring to `schema/tables/10_focus_commitments.yaml` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`schema/tables/10_focus_commitments.yaml`](../../../../../schema/tables/10_focus_commitments.yaml). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 23 | [Y09-14](../detail/Y09.md#y09-14) | final judgment | schema/tables/09_focus_publication.yaml line 285: 'KEPT, CREW_CHANGED, MOVED, DEFERRED, UNSAFE, OUT_OF_HORIZON or NULL when not defended.' -> 'Outcome of the focus.CommitmentResult row whose NewAssignmentId is this assignment: KEPT, CREW_CHANGED or MOVED for a defended commitment, OUT_OF_HORIZON for a re-planned incumbent task outside the window; NULL when no incumbent task maps to this assignment (DEFERRED, UNSAFE, COMPLETED and PERFORMED have no assignment; a MERGED piece is shown by the outcome of the earlier piece).'; then run python tools/schema_tool.py generate. No change to schema/tables/10_focus_commitments.yaml is required. |
