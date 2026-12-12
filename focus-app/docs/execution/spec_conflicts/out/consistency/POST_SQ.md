# Completeness after SQ · 2026-12-12

The surviving closing records yielded no additional specification disagreement. Under [the reader instructions](../../METHOD_READER_INSTRUCTIONS.md) §8, changes to existing corrections belong to their entries. I checked references against the 1,471 original reports in `units/*/findings.jsonl`, including folded and refuted reports. The separate elapsed-time check that produced SR-01 is outside these historical notes.

Paths below start at `spec_conflicts/` for review evidence and at the repository root for specification sources.

## What survived

- `out/reader_notes.txt` has 676 headers. I reread the 79 `clusters` and 23 `letters` notes and the 15 notes labelled `judge:075–076`, `third:082`, `mopup:SP`, `reconcile:042–045,048`, `reconcile3:046–047` and `notes:23–26`. The 391 distinct ledger identifiers found in these 117 notes all exist. The chunks overlap the previous passes. Do not add 117 to the historical count of 670.
- The closing summaries assumed by the continuation brief are missing. The cluster notes cover rounds 1 and 2 (29 and 50 batches), as do the letter notes (19 and 4 batches). For example, the two `clusters:01` notes at lines 2813 and 3374 concern P01-01/WB-34 and P01-05/P01-04. Closing case 001 starts with SO-07. Both `letters:01` notes (2204 and 6050) cover 40 entries each. The closing letter check covered 29. No journal or handout list survives to recover remarks omitted from the saved answers.
- I read closing `out/consistency/clustersv_01.json` through `clustersv_18.json` (under `round3/` after archiving). All 90 cases 001–090 occur once, with 32 AGREE, 29 SAME, 22 TOGETHER and 7 DISAGREE. All 131 identifiers in the cases exist. `lettersv_01.json` contains an empty array. I checked the IDs in all 134 requests, including the 59 carried forward in `requests_r3.json`. I read the remarks in `requests_26.json`, `requests_27.json`, `requests_m3.json`, `requests_new.json`, the 53 remarks in `applynotes_26.json` and `applynotes_27.json`, and the dispositions of chunks 23–27 in SP and SQ.
- I checked the five closing families against `out/adjudications.jsonl` lines 879–895 and `out/third_readings.jsonl` line 776. The first 16 new final rulings and one new third reading cover cases 001/002, 023, 032, 046/047. Case 033 already had a ruling at line 879 reserving prompt 18 line 100 for P15-18. The initial follow-up covered replacements through final line 906 and third line 778. The checks below cover the remaining changes through lines 923 and 779 respectively. These retain the four-argument weekly worker call, the Q25 reference and the app-role DETACHED check before the stager performs READBACK.

## Potential omissions checked

| Source | Evidence and disposition |
| --- | --- |
| Closing case 032 and `applynotes_26.json` item 26 | **P15-17, P18-08, P19-23 and Q03-03.** In prompt 17 lines 65–66, `plan` returns a validation receipt. Prompt 20 lines 188–190 and prompt 19 lines 106–115 also validate. The receipt required for staging must match the stored bytes (`sql/programmability/03_publication.sql` line 97). These entries cover the handoff and checks. |
| Item 37 | **P01-01 and WB-34.** Prompt 01 lines 213 and 291 require open-decision labels. Registry 03 line 409 calls `gridiron.enabled` a fixture default, and `fixtures/policies/gridiron-v1.json` lines 661–665 list it under OD-20. |
| Item 44 | **P06-02 and P02-14.** In prompt 07 lines 182–183, `PoolsStep` returns `pools`. The payload in prompt 06 lines 296–297 omits it. Both corrections add the section. |
| Closing case 087 and item 25 | **Y03-03 and R10-03.** The writer at `schema/tables/13_focus_analytics.yaml` line 200 repeats the pipeline-step description at `03_focus_control.yaml` line 188. Reference 10 line 152 treats dispatch as app-worker work. The application note covers the additional location. |
| Closing case 012 and `applynotes_27.json` item 3 | **P05-02.** Rule 10 in prompt 05 lines 95–97 names just schema files 01 and 02. Reference 09 lines 218 and 672 and schema 06 line 21 identify the derived team-inference source. The ruling at `adjudications.jsonl` line 875 includes that clause. |
| Other observations | Typed policy access, late-risk timing, rate-loader exits, workforce notes and league enqueue permissions trace to SN-01, P20-09, X-RC-22, P07-08/09 and SP-01/02. Prior dispositions are in `units/SN/notes_18_result.md`, `units/SP/notes_24_result.md` and `units/SQ/notes_26_result.md`. Cases 062–064 discuss the contents of a proposed retention test. No passage says that future file already exists. |

The three items labelled NEW_DIFFERENCE in the saved remarks are the first three rows above. Each was already recorded. No candidate from the historical closing records remained unchecked. The completeness pass cannot recover an observation absent from every saved record.

## Counting mentions and checking citations

The 290 historical mentions have overlapping categories totaling 292. The excess occurs in SK. In `units/SK/notes_07_result.md` M5 is partly covered by P19-08 and adds SK-03. In `units/SK/notes_09_result.md` item 1 adds SK-04 for three tests and rejects the concern for three others. Item 18 also combines a rejected concern with a reference to an existing entry. The historical aggregate is preserved. The missing counting instructions prevent exact reconstruction of how each compound mention was assigned.

Across 1,412 reports surviving the second reading, 2,692 primary quotations matched within the recorded range and 24 required the tool’s one-line tolerance. Another 108 primary sides record absences, which require reader judgment. Of the supporting quotations, 37 used the same tolerance. The render resolves offsets after folding, keeping the original reports and grouping intact.

## Disposition of the new checks

I checked the follow-up remarks against the revised rulings and the stored case files. The remaining points concern how to apply the corrections.

- Case 033 in round 3 already gave prompt 18 line 100 to P15-18. The SM-01 packet needed no further ruling. Cases 001/002, 023, 032 and 046/047 received revised rulings. The handoff now separates provisional plan selection from publication FINAL and DETACHED under the app role, followed by staging and READBACK.
- Of 20 original application notes marked HOLDS, the revised entries resolve `applynotes_26.json` items 6, 7, 8 and 10 (decision labels, range, the shared admission row and worker permissions) and `applynotes_27.json` item 7 (Q25). The [correction list](../../CORRECTIONS.md) retains the other 15 plus one note on explicit week selection from round 4 case 035.
- Round 4 cases 001 and 009 identified two ambiguities in the proposed rule 9. Quality reissues the graph after materialization and propagation precedes the phase model check. The operative text in all four revisions agrees. P02-14's earlier rationale refers to the originating writer. Its explicit exception and revised comment cover the second write. Round 5 found no further conflict. The side checks use excerpts, so for the disputed order we also compared the full replacement text to prompt 12 lines 316–321.
- The timing review produced [SR-01](../../detail/SR.md#sr-01), recorded separately after a second reader challenged it and a final judgment confirmed the comparison error. The other timing observations concern evidence to gather after build release, or are covered by existing entries including P17-08, P19-21 and R10-17.
