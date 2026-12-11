# Corrections proposed for `sql/programmability/02_source_runs.sql` (3)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/programmability/02_source_runs.sql`](../../../../../sql/programmability/02_source_runs.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 2-4 | [Q02-06](../detail/Q02.md#q02-06) | second reader | sql/programmability/02_source_runs.sql lines 2-4: 'only when every mandatory dataset is ROWS or CERTIFIED_EMPTY' -> 'only when every dataset row stored with Mandatory = 1 is ROWS or CERTIFIED_EMPTY (the worker checks that all required datasets are present; this is a backstop)' |
| 8 | [Q02-05](../detail/Q02.md#q02-05) | second reader | sql/programmability/02_source_runs.sql line 8: 'Error numbers 51101–51149' -> 'Error numbers 51101–51129' |
| 8 | [X-RC-18](../detail/X-RC.md#x-rc-18) | second reader | sql/programmability/02_source_runs.sql line 8: '51101–51149' -> '51101–51129'. |
