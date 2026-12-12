# Corrections involving or referring to `docs/sql/INDEX.md` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`docs/sql/INDEX.md`](../../../../../docs/sql/INDEX.md). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [P02-24](../detail/P02.md#p02-24) | third reading | prompts/02_CANONICAL_DOMAIN.md line 37: 'Typed protocols (interfaces) for repositories and services named in §6.4.' -> 'Typed protocols (interfaces) for the services named in §6.4.'; lines 198-199: '· repository protocols for every table family in `docs/sql/INDEX.md` (one interface, a fixture implementation and a SQL implementation in stage 04).' -> '. Repository protocols are declared by stage 04 in `focus/data/repositories.py` (architecture §6).' |
| 224 | [P25-08](../detail/P25.md#p25-08) | final judgment, reconciled | schema/tables/14_gridiron.yaml lines 891-892: 'MVP_POINTS_LEADER for a person-player only when player cards and individual leaderboards are enabled, or in FIXTURE leagues' -> 'MVP_POINTS_LEADER for a person-player only when gridiron.individual_leaderboard.enabled is true and the league shows player cards'; then run python tools/schema_tool.py generate so that the generated copies of the purpose text (docs/sql/14_gridiron.md line 1020, docs/sql/INDEX.md line 224, sql/ddl/14_gridiron.sql) follow; never hand-edit them. No change to docs/reference/12_GRIDIRON.md, docs/reference/03_POLICY_REGISTRY.md or prompt 25. |
