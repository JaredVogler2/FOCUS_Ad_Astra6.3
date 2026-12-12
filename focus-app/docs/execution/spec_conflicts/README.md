# spec_conflicts — the register's detail, data and tools

The register itself is [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md). This folder holds everything behind it.

| Path | What it is |
| --- | --- |
| [`OWNER_DECISIONS.md`](OWNER_DECISIONS.md) | every difference that waits for the owner, in full |
| `BEHAVIOR_PLAN.md`, `BEHAVIOR_SCORE.md`, `BEHAVIOR_MONEY.md`, `BEHAVIOR_ACCESS.md`, `BEHAVIOR_HISTORY.md`, `BEHAVIOR_INTERFACE.md`, `BEHAVIOR_NONE.md` | the differences that change the build, one page per kind of effect |
| [`CANNOT_PASS.md`](CANNOT_PASS.md) | gates and tests that cannot pass as written, by stage |
| [`REFERENCE_PAGES.md`](REFERENCE_PAGES.md) | the differences in which both sides are normative reference pages |
| [`EDITORIAL.md`](EDITORIAL.md) | names, counts and references that disagree without changing the build |
| [`CORRECTIONS.md`](CORRECTIONS.md), `corrections/<file>.md` | every proposed correction: an index, and one page per file that would change, in line order |
| [`REFUTED.md`](REFUTED.md) | reports that did not stand, with the reason |
| [`all_differences.csv`](all_differences.csv) | one row per difference (sortable, filterable) |
| `register.json` | the same, machine-readable, with quotes. The fields `depends`, `recomputed` and `safer` are the first reader's words, kept as reported; what is in force is in `recommend`, `basis`, `correction`, `needs_owner` and the reason fields |
| `detail/<unit>.md` | every difference in full, grouped by the check that reported it |
| `units/<unit>/` | the ledger as written by the readers: `findings.jsonl` (as recorded), `verdicts.jsonl` (second reading), `DONE.json` and `VERIFIED*.json` (what was covered), `progress.md`, and for the censuses `candidates.tsv` (the mismatches the script reported) |
| `out/adjudications.jsonl` | the final rulings (one JSON object per line; the last line for an id is the one in force; a ruling's "A" and "B" are the two sides of the report whose id it carries) |
| `out/third_readings.jsonl` | the third readings, in the same format |
| `out/merges.jsonl` | reports that a final judge or a third reader ruled to be one and the same difference, folded together (each fold was compared again in the consistency pass) |
| `out/splits.jsonl` | reports that a final judge ruled to be a different difference from the reports whose passages they share, kept apart; with `hard`, reports a checker found to be a different difference after they had been folded, taken out again |
| `out/seen.json` | historical packet coverage where recorded, including the original packet name and the reports and third readings of its group that the packet showed (so that rulings written apart can be told from rulings written in sight of each other) |
| `out/consistency/` | the consistency pass. Checkers' answers: `groupsv_*.json` (folded differences whose rulings were written apart), `lettersv_*.json` (recommended side against the entry's own basis and correction), `requests_*.json` and `clustersv_*.json` (what judges asked to be kept in agreement, and whether it is), `detect_*.json` (corrections that collide in one file). Collected from them: `compatible.json` (folded differences where one ruling stands for all, and which further corrections are kept), `splits_proposed.json`, `to_reconcile.json` (sent to a reconciling judge), `together.json` (edits of the same lines to apply as one), `duplicates.json` (entries a checker found to be one difference recorded under two ids). The first two rounds included per-file checks. Rounds 3–7 focused on changes and related edits. `round1/` through `round6/` preserve earlier results. The top level holds round 7, including unchanged sets in `carried.json`. `applynotes_*.json` preserves the earlier application remarks. See [the closing review](out/consistency/POST_SQ.md) for their disposition. |
| `report_facts.json`, `report_meta.json` | Required inputs. The first preserves notes, historical counts and owner items. Run `meta.py` to update the second from the facts and ledger before rendering. |
| `out/reader_notes.txt` | surviving reader notes. Some closing summaries are unavailable |
| `units/SJ/notes_*`, `units/SK/notes_*`, `units/SL/notes_*`, `units/SM/notes_*`, `units/SN/notes_*`, `units/SO/notes_*`, `units/SP/notes_*`, `units/SQ/notes_*` (`…_mentions.md`, `…_result.md`) | the eight completeness passes: every difference a reader or judge mentioned without recording it, and what became of it |
| [`METHOD_READER_INSTRUCTIONS.md`](METHOD_READER_INSTRUCTIONS.md) | the instructions each kind of reader received, word for word |
| `legacy/WB_raw.json` | the free-text result of the first cross-check of the reference pages (2026-12-04), re-established in the ledger as unit `WB` |
| `units.json` | what each unit was asked to check |
| `tools/sc.py` | the ledger tool; it accepts a finding only if both quotes stand at the cited lines |
| `tools/consolidate.py`, `tools/render.py` | merge the ledgers, fold repeated reports, select what gets a final ruling or a third reading, render the pages |
| `tools/checksaved.py` | check that every ruling a judge wrote is stored, under the report it was written on (needs the judges' work folders, which are not kept here) |
| `tools/notes.py`, `tools/meta.py` | collect the readers' closing notes for the completeness passes; compute the counts quoted on the main page |
| `tools/consist.py` | the inputs of the consistency checkers and the collection of their answers |
| `tools/census/*.py` | re-runnable censuses of one kind of name or number across every specification file |

Unit ids: `P00`…`P31` a stage prompt checked against everything it names; `X-…` a census (settings, policy keys, CLI
commands, reason codes, API operations, acceptance ids, decision ids, numbers, module names, test names, fixtures);
`R…` a reference page; `Q…` hand-written SQL and its tests; `Y…` schema YAML; `T01` the repository's own tools, CI
workflow and data files; `WB` the first cross-check of the reference pages (2026-12-04); `SC` the two conflicts recorded
before the full check began; `SA` two differences met while the owner's economics addendum was answered; `SJ`, `SK`, `SL`, `SM`, `SN`, `SO` and `SP` differences that readers and judges mentioned in their notes without recording them (the eight completeness passes; the last one found none, so unit `SQ` is empty);
`SR` the review of elapsed time at the warning and publication limits, `SS` the check of qualification intervals and candidate starts, and `ST` the check of projection cleanup, source order and read consistency.
`X-FIX2`, `X-API2` and `X-ACC2` cover the parts that the censuses `X-FIX`, `X-API` and `X-ACC` reported as not reached. A
difference keeps the id of the first report that found it; later reports of the same difference are listed with it.

## Using the tools

All tools are standard-library Python and find the specification root from their own location (or `SC_SPEC`).

```bash
python3 tools/sc.py status            # every unit: reports, second readings, refuted
python3 tools/sc.py recheck           # after the specification is edited: which recorded quotes no longer stand
python3 tools/census/X-SET.py         # rebuild one census (writes units/X-SET/occurrences.tsv and candidates.tsv)
python3 tools/consolidate.py merge    # counts by class and by what the difference affects
python3 tools/meta.py                 # refresh metadata from the ledger and report_facts.json
python3 tools/consolidate.py render ..   # re-render ../SPEC_CONFLICTS.md and this folder from the ledger
```

`recheck` is the way to follow a correction pass: an entry whose quoted passage is no longer in its file has been
changed (corrected or moved) and can be closed or re-read.
