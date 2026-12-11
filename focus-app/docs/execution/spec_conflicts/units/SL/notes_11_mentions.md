1. judge:048 - usp_PurgePlanReadModel refuses keep periods under 7 days (sql/programmability/09_retention.sql:21) vs registry: purge procedures refuse anything shorter than retention.minimum_keep_days = 30 (03_POLICY_REGISTRY.md:207).
2. judge:047 - Gridiron purge procedures (08_gridiron.sql:460,493) write no focus.RetentionRun row and focus_retention lacks INSERT, while prompt 25:53 says each Gridiron retention kind writes a RetentionRun receipt.
3. judge:060 - 06 G00 uses a third quarantine-code name STATUS_UNSUPPORTED (R06-01, "needs its own correction") - spot-check id.
4. judge:061 / third:004 - schema/tables/09_focus_publication.yaml:374 gives CERT_REQUIREMENTS_UNKNOWN while the catalog code is REQUIREMENTS_UNKNOWN.
5. judge:041 - prompt 05:254 and prompt 06:278/305 state demo census "17 admitted, 1 blocked" as of stage 06, but the one blocked job TST6B is blocked by stage 08/09 rules; prompt 12:180 says counts are final dispositions after propagate.
6. third:041 - DUE_POLICY_UNSUPPORTED appears only in schema/tables/07_focus_snapshot_economics.yaml:27 (orphan code; should be its own entry).
7. third:004 - prompt 06 gives rates load exit 1 for invalid input while page 10's general exit map gives 2 (noted in R02-02).
8. third:004 - OD-11 bundle live_effect text implies a consequence for executable plans that its INFO effect does not express (rebuild-v1.json:1219).
9. third:003 - whether dispatch uses CERT_* codes is a separate difference P08-V01 - spot-check id.
10. third:051 - prompt 01 line 240 says policy_id = POL-<semantic hash>, vs 03_POLICY_REGISTRY line 39 PolicyId = POL-<content hash>.
