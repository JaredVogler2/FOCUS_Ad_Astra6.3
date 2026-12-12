# Corrections involving or referring to `tools/economics_seed.py` (2)

In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: [`tools/economics_seed.py`](../../../../../tools/economics_seed.py). Nothing has been applied.

| line | id | checked by | correction |
| ---: | --- | --- | --- |
| — | [T01-02](../detail/T01.md#t01-02) | third reading | prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md lines 56 and 136: 'tools/verify_sql_server.sh' -> 'tools/verify_sql_server.sh`, `tools/economics_seed.py'; prompts/04_SQL_SERVER_PERSISTENCE.md line 37: add `tools/economics_seed.py` to the copied files; docs/reference/10_PIPELINE_AND_OPERATIONS.md line 200: add `tools/economics_seed.py` to the tool list; section 7.1 `schema` job script: append '; `python tools/economics_seed.py --check`'. |
| 191 | [Q12-05](../detail/Q12.md#q12-05) | final judgment | sql/programmability/12_economics.sql line 150: remove the parameter '@ActivatedBy nvarchar(128),'; line 180: '@ActivatedBy' -> 'ORIGINAL_LOGIN()'. tools/economics_seed.py line 191: remove ", @ActivatedBy = N'tools/economics_seed.py'" and regenerate sql/seed/01_airline_economic_proxy.sql (line 237); adjust any sql/tests call that passes @ActivatedBy; re-run tools/verify_sql_server.sh. schema/tables/07_focus_snapshot_economics.yaml line 258: 'Activating principal.' -> 'Activating principal (ORIGINAL_LOGIN() of the caller, as LoadedBy).' |
