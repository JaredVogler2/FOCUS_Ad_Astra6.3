# Corrections involving or referring to `fixtures/policies/gridiron-v1.json` (1)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`fixtures/policies/gridiron-v1.json`](../../../../../fixtures/policies/gridiron-v1.json). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| 81 | [R12b-14](../detail/R12b.md#r12b-14) | third reading | docs/reference/03_POLICY_REGISTRY.md line 328: 'Game seed = SHA-256 of (league, season, week, matchup) reduced into the signed bigint range.' -> 'Game seed = SHA-256 of (engine version, league, season, week number, fixture slot) reduced into the signed bigint range (12 §9.1; the value is a label).'; docs/reference/12_GRIDIRON.md line 401: '(`gridiron.seed_derivation`;' -> '(`gridiron.seed_derivation`, whose value is a label: "MATCHUP" is the fixture slot;'. |
