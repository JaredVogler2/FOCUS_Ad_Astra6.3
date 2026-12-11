# Corrections proposed for `fixtures/economics/airline_economic_proxy.csv` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`fixtures/economics/airline_economic_proxy.csv`](../../../../../fixtures/economics/airline_economic_proxy.csv). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [P06-17](../detail/P06.md#p06-17) | second reader | prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md gate block, after line 503: add 'python -m focus.cli rates load --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --scope <fixture scope key> --key AIRLINE-PROXY-2026-11 --decision D-31 --activate --expected-version <N>' twice, then 'python -m focus.cli rates verify --rate-table <RTB id printed by load>'. Optionally, in the line 398 sketch, print status 'match' or 'difference' before returning. |
