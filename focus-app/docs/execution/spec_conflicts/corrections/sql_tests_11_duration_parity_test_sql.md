# Corrections proposed for `sql/tests/11_duration_parity_test.sql` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`sql/tests/11_duration_parity_test.sql`](../../../../../sql/tests/11_duration_parity_test.sql). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 51 | [Q07-03](../detail/Q07.md#q07-03) | second reader | Either sql/tests/11_duration_parity_test.sql l.51, 72 and the two other THROWs: 59701/59702/59703/59704 -> 59601/59602/59603/59604 (unused range); or sql/tests/07_eligibility_test.sql l.10: 'Ids use the digit 7 so they never collide with other test files.' -> 'Ids use the digit 7.' |
