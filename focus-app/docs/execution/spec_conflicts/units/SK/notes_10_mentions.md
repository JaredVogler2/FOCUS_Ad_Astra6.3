1. mopup:X-SET - prompts/31:424 selects SQL Server tests with marker `sql`, prompts 05-12 mark them `sqlserver` (seen, not added).
2. mopup:X-SET - prompts/04:44 puts the repository contract suite in tests/integration; ref 10:211 and prompts/31:397 put it in tests/sql (seen, not added).
3. mopup:Y03 - maximum command budget 600 s (prompts/03:100 env setting FOCUS_WORKER_MAX_BUDGET_SECONDS; 11_UI_AND_API.md:284-285) vs api.command_budget_max_seconds = 1800 (fixtures/policies/rebuild-v1.json:1113-1114; 03_POLICY_REGISTRY.md:216); prompt 03 reads it from env not policy (outside packet).
