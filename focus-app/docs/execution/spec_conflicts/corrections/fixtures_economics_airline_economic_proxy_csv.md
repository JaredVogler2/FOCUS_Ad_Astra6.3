# Corrections involving or referring to `fixtures/economics/airline_economic_proxy.csv` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`fixtures/economics/airline_economic_proxy.csv`](../../../../../fixtures/economics/airline_economic_proxy.csv). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [P06-17](../detail/P06.md#p06-17) | final judgment | prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md, gate block after line 503: add twice 'python -m focus.cli rates load --rates fixtures/economics/airline_economic_proxy.csv --customers fixtures/economics/customer_operator_map.csv --scope <fixture scope key> --key AIRLINE-PROXY-2026-11 --decision D-31 --activate --expected-version <N>' and then 'python -m focus.cli rates verify --rate-table <RTB id printed by load>'. Line 508: '`rates load --activate` stores the table (`stored`, then `replayed` on a second call)' -> add 'on a database where the seed has not already loaded the table; where it has, both calls print `replayed`'. Line 398 sketch: print status `match` / `difference` before returning. |
