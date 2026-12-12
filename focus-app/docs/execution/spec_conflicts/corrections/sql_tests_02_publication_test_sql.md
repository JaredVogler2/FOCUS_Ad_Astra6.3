# Corrections involving or referring to `sql/tests/02_publication_test.sql` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/tests/02_publication_test.sql`](../../../../../sql/tests/02_publication_test.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [Q06-16](../detail/Q06.md#q06-16) | final judgment | sql/programmability/03_publication.sql 90-93: 'DECLARE @candidatePurpose varchar(16), @sourceRunId varchar(80); SELECT @candidatePurpose = c.Purpose, @sourceRunId = s.SourceRunId' -> also declare '@namespace varchar(16)' and select '@namespace = s.Namespace'; after line 96 add: IF @namespace = 'SCENARIO' THROW 51605, 'PURPOSE_NOT_PUBLISHABLE: a candidate built on a SCENARIO snapshot cannot be staged', 1; add one case to sql/tests/02_publication_test.sql and re-run tools/verify_sql_server.sh. (No change to 10_analytics.sql or the schema files.) |
