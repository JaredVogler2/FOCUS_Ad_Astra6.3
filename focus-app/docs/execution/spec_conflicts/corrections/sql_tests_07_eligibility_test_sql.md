# Corrections proposed for `sql/tests/07_eligibility_test.sql` (3)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/tests/07_eligibility_test.sql`](../../../../../sql/tests/07_eligibility_test.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [R07b-14](../detail/R07b.md#r07b-14) | third reading | docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md line 677: 'Proved in SQL by `sql/tests/07_eligibility_test.sql`.' -> 'The superset case is proved in SQL by `sql/tests/07_eligibility_test.sql`; the B2 substitution by the Python tests (prompt 08, A12/A244).' |
| 10 | [Q07-03](../detail/Q07.md#q07-03) | second reader | Either sql/tests/11_duration_parity_test.sql l.51, 72 and the two other THROWs: 59701/59702/59703/59704 -> 59601/59602/59603/59604 (unused range); or sql/tests/07_eligibility_test.sql l.10: 'Ids use the digit 7 so they never collide with other test files.' -> 'Ids use the digit 7.' |
| 68 | [Y01-09](../detail/Y01.md#y01-09) | second reader | schema/tables/01_source_web_app.yaml line 780: 'pk: [BEMS_ID]' -> 'pk: [BEMS_ID, EFFDT]' then regenerate. |
