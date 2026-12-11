# chunk 21 mentions
M1 reconcile:027 - docs/reference/06 G31 line 366 lists CERT_REVOKED but not CERT_EXPIRES_DURING_WORK, while prompts/19 l.169, prompts/18 258-266/346 and schema 08_focus_planning.yaml treat CERT_EXPIRES_DURING_WORK as a dispatch violation code.
M2 reconcile:026 - declared-load mapping has three names: `active_loads` (09, prompt 06), `active_load_ids` (prompt 10 l.47, 249, 503), `receipt_active_loads`/`receipt_loads` (prompt 10 l.154, 425); build_cs_facts pseudo-code never uses the parameter.
M3 reconcile:028 - prompts/31 l.373 (LG-03 evidence) names only A89 and A98, while A143/A161 rows also wait for LG-03 (l.312 after correction, l.317).
M4 reconcile:028 - FOCUS_VERIFY_PASSWORD (tools/verify_sql_server.sh; prompts 04, 20-23, 26, 31) is a FOCUS_* name absent from the closed settings list (registry section 7 / prompts/03 4.2); preflight would report it as ignored.
M5 reconcile:029 - prompts/01 l.134 lists the secrets to wrap without FOCUS_TRUSTED_PROXY_SECRET_REF or FOCUS_GRIDIRON_IDENTITY_KEY_REF.
M6 reconcile:017 - prompts/09 l.189 gives `duration-stats` exit 3 for parity drift, while the exit map says 3 = unavailable.
M7 reconcile:017 - prompts/30 l.289 gives BENCHMARK_INVALID exit 1 (map: invalid result = 2).
M8 reconcile:040 - `gridiron-week` CLI (prompt 25 l.54, page 10 l.188) has no key option, yet page 12 l.577 keys WeekRun by pipeline id or command key.
M9 reconcile:040 - gridiron.WeekRun.TriggerKind (PIPELINE/COMMAND/REVISION, NOT NULL, 14_gridiron.yaml l.380) has no stated source in claim_week_run(week_id, key, owner, lease_seconds) or the worker signature.
