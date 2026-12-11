# Corrections proposed for `docs/sql/05_focus_snapshot_work.md` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`docs/sql/05_focus_snapshot_work.md`](../../../../../docs/sql/05_focus_snapshot_work.md). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [Y05-02](../detail/Y05.md#y05-02) | final judgment | schema/tables/05_focus_snapshot_work.yaml line 619: 'Zone used to turn CS dates into instants (dataset policy); NULL = CS_SOURCE_TIMEZONE_MISSING.' -> 'Site zone (policy shift.timezone) used to turn CS dates into instants, never the dataset zone (09 section 2.4, DC-03); NULL = CS_SOURCE_TIMEZONE_MISSING.' Then run tools/schema_tool.py generate (docs/sql/05_focus_snapshot_work.md follows). |
