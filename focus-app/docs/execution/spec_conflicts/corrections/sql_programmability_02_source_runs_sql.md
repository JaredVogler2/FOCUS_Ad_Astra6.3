# Corrections involving or referring to `sql/programmability/02_source_runs.sql` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/programmability/02_source_runs.sql`](../../../../../sql/programmability/02_source_runs.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 2-4 | [Q02-06](../detail/Q02.md#q02-06) | third reading | sql/programmability/02_source_runs.sql lines 2-4: '-- Enforces in the database, not by an unverified caller flag:' -> '-- Enforces in the database (backstops; the worker's admission checks run first):' and 'only when every mandatory dataset is ROWS or CERTIFIED_EMPTY' -> 'only when every dataset row stored with Mandatory = 1 is ROWS or CERTIFIED_EMPTY (the worker checks that every required dataset is present)'. |
| 8 | [Q02-05](../detail/Q02.md#q02-05) | final judgment | sql/programmability/02_source_runs.sql line 8: '-- Error numbers 51101–51149 (51110 is the generated SourceDataset sealed trigger).' -> '-- Error numbers 51101–51129 (51110 is the generated SourceDataset sealed trigger; 51130–51149 belong to 12_economics.sql).' |
