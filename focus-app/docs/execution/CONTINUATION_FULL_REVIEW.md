# Continuation brief — the full-scale review of the specification

> **Update after the review, 2026-12-12.** Phase A is complete. Start with the [owner list](OWNER_REVIEW.md),
> [final register](SPEC_CONFLICTS.md), [end-to-end review](END_TO_END_PERFORMANCE.md) and [grading review](PERFORMANCE_GRADING.md).
> The original handoff below preserves the earlier checkpoint. Its open cases, missing inputs and counts have
> been superseded. See [progress](PROGRESS.md) for the current state. Stage 01 still needs the owner's release.

> Written 2026-12-12 for a coding agent that starts with no chat history and has to carry the full-scale review
> to its end. Everything below was reconstructed from this repository (execution docs, the conflict ledger, its
> tools, commit history and pull requests #1–#6) and the commands in section 12 were re-run on 2026-12-12 to check
> it. Where this page and a file it cites disagree, the cited file wins; tell the owner what you found.

---

## 0. In one minute

- **What this repository is.** The complete specification for building **FOCUS with Gridiron** (a whole-fleet
  scheduler for aircraft final assembly that minimizes late-delivery dollars, its pre-shift pipeline, team-shift
  scoring and a football-league presentation of the same scores), plus the start of the application in
  `focus-app/`. Start from `AGENTS.md` and `README.md` for the product.
- **What "the full-scale review" is.** On 2026-12-04 the owner paused the build (decision **A-07**, "Pause, full
  report first") and asked for *one complete, verified list of every place where the specification disagrees with
  itself*, each with a recommended reading and the smallest correction, before any application code is written. That
  list is the **specification conflict register**: [`SPEC_CONFLICTS.md`](SPEC_CONFLICTS.md), with everything behind it
  in [`spec_conflicts/`](spec_conflicts/README.md). The method was reset on 2026-12-11 (decision **A-08**) so that an
  interruption loses nothing.
- **Where it stands.** The register is a **draft checkpoint** (merged in PR #6, commit `8112823`): 1,471 reports, 858
  differences that stand, 63 that do not, 10 owner questions, 594 that change the build, 254 editorial, 83 gates or
  tests that cannot pass as written. Every difference has been read twice and then ruled on by a final judge or read a
  third time; rulings were cross-checked in two rounds and a closing check.
- **What is left to finish the register** (section 7, then section 8 phase A):
  1. Rule on the **closing-check cases** that still disagree (seven listed; six still open, one looks settled by the
     last stored ruling), store and verify the rulings.
  2. Re-create the uncommitted input file `spec_conflicts/report_facts.json` (without it, a re-render silently drops
     content — section 7.2).
  3. Print the **notes for whoever applies the corrections** (20 remarks that hold) and the final counts; render the
     finished register; update `PROGRESS.md`, `STATUS.json`, `evidence/00/REPORT.md`.
- **After that** (section 8 phases B–D): hand the owner one consolidated question list, wait for the owner to decide
  what is corrected and to release the build; only then does stage 01 start.
- **Hard rules.** No file of the specification is created, edited or deleted (A-01, A-07 point 6) unless the owner
  says so in their own words. No application code until the owner releases the build. Report both sides, never guess.

---

## 1. Read these first, in this order

| # | File | Why |
| ---: | --- | --- |
| 1 | `CLAUDE.md`, `AGENTS.md` (repository root) | Repository rules and the product brief; non-negotiables (honesty, unknown stays unknown, one authority per rule, schema generated from `schema/`). |
| 2 | [`PROGRESS.md`](PROGRESS.md) | The session log the specification requires every session to read first and update last. Its 2026-12-11 entry predates the closing check (section 7.5); the 2026-12-12 entry points here. |
| 3 | [`DECISIONS.md`](DECISIONS.md) — A-01 … A-08 | Why the app lives in `focus-app/` (A-01, A-05), how differences are handled (A-06), the pause (A-07), the restart method (A-08). |
| 4 | [`OWNER_REQUIREMENTS.md`](OWNER_REQUIREMENTS.md) Part 3 | The owner's rulings in the owner's own words. |
| 5 | [`SPEC_CONFLICTS.md`](SPEC_CONFLICTS.md) | The register (draft). Section 1 is the one-page result; section 6 the method; "Limits of this register" the known weaknesses. |
| 6 | [`spec_conflicts/README.md`](spec_conflicts/README.md) | Map of the ledger, the rulings and the tools. |
| 7 | [`spec_conflicts/METHOD_READER_INSTRUCTIONS.md`](spec_conflicts/METHOD_READER_INSTRUCTIONS.md) §7, §9, §11, §12 | Word-for-word instructions given to final judges, third readers, consistency checkers and reconciling judges. Re-use them unchanged. |
| 8 | [`BRIEF_RECONCILIATION.md`](BRIEF_RECONCILIATION.md), [`BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`](BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md) | The owner's brief of 2026-12-04 against the specification (a separate review, finished; 52 + 5 owner questions). |
| 9 | [`../../evidence/00/REPORT.md`](../../evidence/00/REPORT.md), [`ROOTS.md`](ROOTS.md), [`STATUS.json`](STATUS.json) | Stage 00 gate, the verified baseline, stage status. |

The owner's brief itself is [`OWNER_BRIEF_2026-12-04.md`](OWNER_BRIEF_2026-12-04.md) (verbatim; Addendum 1 at the end).

---

## 2. Goals

**Goal of the product** (from `AGENTS.md`): schedule every aircraft with open work through delivery at the lowest
late-delivery cost without breaking a constraint (exact dollars: the owner's airline economic proxy rate × minutes
late ÷ 1,440, due at CS744 unload + 2 days, compared lexicographically after feasibility and kept commitments); run
before each of three shifts within 20 minutes from data cut to accepted plan; score each team's shift against the plan
accepted before it started, in one formula; present the same facts as the Gridiron league without a second score.

**Goal of the review** (A-07; the owner answered "Pause, full report first", choosing the option that read, as recorded in `OWNER_REQUIREMENTS.md` 3.2): "Stop building now. I sweep all
32 stage prompts against the reference pages, schema and SQL, and give you one complete, verified list of every
difference with a recommended reading, so the specification can be corrected before any application code is written."
A-07 widened "every difference" to every reference page, the hand-written SQL, the schema YAML and names shared across
stages; required a second, adversarial reader for every finding; and kept the owner as the one who decides what is
corrected.

**Definition of done for the review**: the register is no longer a draft (its status line says it is finished); every
closing-check case is ruled on and verified; the notes for whoever applies the corrections are printed; counts are
final and recomputed by `tools/meta.py`; the execution register (`PROGRESS.md`, `STATUS.json`, `evidence/00/REPORT.md`)
says so; the owner has one consolidated list of questions with the default in force for each.

---

## 3. Repository and branch map

```
/ (specification root — READ-ONLY for this build; commit d6ba4aa is the reviewed text)
├── AGENTS.md, CLAUDE.md, README.md
├── prompts/00_READ_FIRST.md … 31_ACCEPTANCE_RELEASE_OPERATIONS.md, README.md   (32 stage prompts)
├── docs/reference/00_INDEX.md … 16_SCORING_LAB_TESTING_GUIDE.md                  (normative reference pages)
├── docs/sql/                     (generated data dictionary + hand-written 00_SCHEMA_GUIDE.md)
├── schema/focus_schema.yaml, schema/tables/01…14_*.yaml, schema/roles.yaml, schema/object_allowlist.json (authority)
├── sql/ddl/ (generated), sql/programmability/ (hand-written + 01 and 90 generated), sql/seed/ (generated), sql/tests/01…12
├── tools/schema_tool.py, tools/economics_seed.py, tools/verify_sql_server.sh
├── fixtures/economics/ (owner's rate table, 94 rows), fixtures/policies/*.json
├── .github/workflows/verify-spec.yml (schema check + SQL Server 2022 install and tests on every push)
└── focus-app/                    (the application root, A-01; so far documents only)
    ├── docs/execution/           ← this page and every other execution document
    │   ├── PROGRESS.md, STATUS.json, DECISIONS.md, OWNER_REQUIREMENTS.md, OWNER_BRIEF_2026-12-04.md, ROOTS.md, SELF_CHECK.md
    │   ├── BRIEF_RECONCILIATION.md, BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md
    │   ├── SPEC_CONFLICTS.md     (rendered register — never hand-edit, re-render)
    │   └── spec_conflicts/       (ledger, rulings, tools, rendered detail pages; see section 5)
    └── evidence/00/              (stage 00 report, baseline SQL log, economics recheck scripts and outputs)
```

**Branches and pull requests**

| Branch | Role |
| --- | --- |
| `claude/friendly-dirac-tg7fyd` | **Integration branch.** Every merged PR (#4, #5, #6) targets it. Base new work and new PRs on it. |
| `main` | Behind by 16 commits (stops at PR #2's merge, 2026-11-16). Do not base review work on it. |
| `claude/vigilant-wright-afqh5c`, `claude/spec-conflict-report-…`, `claude/spec-conflict-register-…` | Merged session branches. The two commits each of the first two that are not in the integration branch are earlier versions of commits that were merged in rewritten form; nothing on them is missing from the integration branch. |
| `claude/project-thread-i9etga` | The branch that adds this page. |

| PR | Merged | What |
| ---: | --- | --- |
| #1, #2 | 2026-11-15/16 | The specification itself, scoring policy decision record, scoring lab guide. |
| #4 | 2026-12-11 | Stage 00 register and first specification conflict report (build paused). |
| #5 | 2026-12-11 | Stage 00 close-out: evidence, brief reconciliation, decision A-08. |
| #6 | 2026-12-11 | Economics addendum answer; the conflict register's draft checkpoints. |

---

## 4. Architecture map of what is under review

The review reads the specification, not code. Its parts, and how they rank when they disagree (the **authority
order**, used by every judge; source: `METHOD_READER_INSTRUCTIONS.md` §7/§12 and A-06):

1. Dated owner decisions in `docs/reference/04_DECISIONS_AND_LESSONS.md` (D-, OD-, DEC-; §9 lists conflicts X-01…X-28
   already resolved — a contradiction resolved there is not new unless a page still states the superseded rule).
2. `schema/tables/*.yaml`, `schema/focus_schema.yaml` (the only schema authority; `schema/roles.yaml` for permissions).
3. `sql/programmability/*.sql` and `sql/tests/*.sql` (they install and pass on SQL Server 2022).
4. `fixtures/policies/*.json` for every policy key, value, unit and authority label.
5. `docs/reference/*.md` — between two pages, the one that owns the topic per `00_INDEX.md`, or says it wins.
6. `docs/reference/13_ACCEPTANCE_CATALOG.md` expected values.
7. `prompts/*.md` — between two prompts, the prompt of the stage that builds the thing.

Same rank and nothing higher settles it → recommendation **NEITHER**, and the owner decides if the choice changes a
plan, a score, money, access or stored history.

**The build the specification describes** (32 stages; detail in `prompts/README.md`): 01–04 setup, domain, host and
security, SQL persistence · 05–06 source contracts, runs and snapshots · 07–13 workforce, certifications, durations,
calendars, precedence/rework/parts, quality, duty ledger and crew selection · 14 economics (the objective) · 15–18
whole-fleet scheduler, commitments, repair, independent validator · 19–20 publication and the pre-shift pipeline ·
21–23 observations, scoring, recognition · 24–25, 28 Gridiron · 26–27 web shell, API and 17 dashboards · 29–31
twin, simulation and scale, acceptance and release. The reference pages own the rules (05 objective, 06 constraints,
07 eligibility, 08 scoring, 09 data sources, 10 pipeline and operations, 11 UI and API, 12 Gridiron, 13 acceptance).

**Where the differences concentrate** (proposed corrections per file, from `SPEC_CONFLICTS.md` §1): page 10 pipeline
and operations (40), page 03 policy registry (35), page 09 data sources (35), page 11 UI and API (31), prompt 20
pre-shift pipeline (28), prompts 02 and 03 (27 each), page 12 Gridiron (25), prompt 01 (24), prompt 06 (23).

---

## 5. How the review works (method and ledger)

**Units.** The specification was cut into 101 units, each read in full by a reader with one question: `P00`–`P31`
(a stage prompt against everything it names), `R…` (reference pages), `Y…` (schema YAML), `Q…` (hand-written SQL and
tests), `X-…` (11 censuses of one kind of name or number through every file, with re-runnable scripts in
`tools/census/`), `T01` (the repository's own tools and CI), `WB` (the first cross-check of 2026-12-04, re-established
with exact quotes), `SC`/`SA` (differences recorded before the check or while answering the economics addendum),
`SJ`…`SQ` (eight completeness passes over readers' closing notes; `SQ` found none), `X-FIX2`/`X-API2`/`X-ACC2` (parts
three censuses had not reached).

**Readings, in order** (each with its instructions in `METHOD_READER_INSTRUCTIONS.md`):

1. First reader records a difference with both passages quoted exactly; `tools/sc.py add` **refuses any finding whose
   quotes do not stand at the cited lines** of the specification.
2. Second reader tries to refute every finding (CONFIRMED / PARTLY / REFUTED) → `sc.py verdict`.
3. Folding: reports citing the same passages are one difference (program); judges and checkers fold more
   (`out/merges.jsonl`) or split (`out/splits.jsonl`).
4. Final judge (the session's own, strongest model) rules on every difference that needs the owner, was disputed,
   changes a plan, score, money, access or stored history, and on random samples → `consolidate.py adjudicate`.
5. Third reader (a reader of the first kind, working to the judge's instructions) rules on the rest; disagreements
   with the second reader go to a final judge → `consolidate.py adjudicate FILE --third`.
6. Completeness passes over all closing notes (`tools/notes.py`).
7. Consistency checks (`tools/consist.py`): inside one folded difference; the recommended side against the entry's
   own text; across differences (what judges asked to keep in agreement, and every correction against every other
   correction of the same file). Disagreements go to a **reconciling judge** (§12 of the instructions), packets cut by
   `consolidate.py reconcile-select`. Rounds: first, confirming (`out/consistency/round1/`, `round2/`), closing (files
   at the top of `out/consistency/`).

**Model use** (A-08 point 5): bulk first and second readings on a second model pool at a lower reasoning setting;
the session's own model for orchestration, final judgments and reconciliation. Readers and judges run as subagents;
each writes only in its own work folder under `spec_conflicts/out/adj/` (not committed) and saves through the tools
after every case, so an interruption loses nothing.

**Where the results live**

| Path | Content | Written by |
| --- | --- | --- |
| `spec_conflicts/units/<unit>/findings.jsonl` | reports as recorded (with exact quotes) | `sc.py add` |
| `spec_conflicts/units/<unit>/verdicts.jsonl` | second readings | `sc.py verdict` |
| `spec_conflicts/units/<unit>/DONE.json`, `VERIFIED*.json`, `progress.md` | coverage | `sc.py done/verified` |
| `spec_conflicts/out/adjudications.jsonl` (879 lines) | final and reconciling rulings — **the last line for an id is in force** | `consolidate.py adjudicate` |
| `spec_conflicts/out/third_readings.jsonl` (775 lines) | third readings, same format | `consolidate.py adjudicate --third` |
| `spec_conflicts/out/merges.jsonl` (305), `splits.jsonl` (8) | folds and splits | `consolidate.py merge-add/same-as/split` |
| `spec_conflicts/out/seen.json` | which reports each ruling's packet showed | `consolidate.py seen` |
| `spec_conflicts/out/consistency/` | checkers' answers and collected lists, per round | `consist.py` |
| `spec_conflicts/out/reader_notes.txt` | every reader's and judge's closing note | orchestrator |
| `spec_conflicts/register.json`, `all_differences.csv`, `detail/`, `corrections/`, `*.md`, `../SPEC_CONFLICTS.md` | the rendered register | `consolidate.py render` |
| `spec_conflicts/report_meta.json` | measured counts and texts of the main page | `tools/meta.py` |

A ruling object's fields: `id`, `ruling` (STANDS / PARTLY / DOES_NOT_STAND), `reconciles`, `reason`, `title`, `plain`,
`class` (BEHAVIOR / EDITORIAL), `matter` (PLAN / SCORE / MONEY / ACCESS / HISTORY / INTERFACE / NONE), `recommend`
(A / B / NEITHER / BOTH_COMPATIBLE — A and B are the sides **of the report whose id the ruling carries**), `basis`,
`needs_owner`, `owner_kind`, `owner_question`, `default_in_force`, `impact`, `correction`, `same_as`.

---

## 6. What has been reviewed and found

**Timeline**

| Date | Event | Record |
| --- | --- | --- |
| 2026-12-04 | Stage 00 read; owner brief and economics addendum received; first sweep of prompts 01–02 found 29 and 36 differences; owner rules "Pause, full report first". | A-02 … A-07 |
| 2026-12-04 | The first checking run stops at the session's weekly usage limit; 65 written findings survive (all re-checked by program). | A-08 |
| 2026-12-11 | "Proceed": check restarted with the ledger; stage 00 gate closed; brief reconciliation (199 findings, 52 questions) and economics answer (BA-1…BA-5) finished. | A-08, PR #5, #6 |
| 2026-12-11 | Register checkpoints: after the ledger (`9ff8a4d`), group check (`80d0415`), cross-difference check (`b8cbf78`), first reconciliation (`7bd3f85`), closing check (`2bf8f95`). | PR #6 |

**Headline numbers** (draft register; `SPEC_CONFLICTS.md` §1, recomputed by `meta.py`):

| | |
| --- | ---: |
| reports filed | 1,471 |
| differences that stand (677 confirmed, 181 in part) | 858 |
| reports that did not stand (`REFUTED.md`) | 63 |
| need the owner (7 business, 3 specification) | 10 |
| change the build, settled by the authority order | 594 |
| editorial | 254 |
| gates or tests that cannot pass as written (`CANNOT_PASS.md`, by stage) | 83 |
| between two normative reference pages (`REFERENCE_PAGES.md`) | 110 |
| with a final judgment / with a third reading | 521 / 377 |
| owner questions raised by readers and settled from the specification (overrulable, end of `OWNER_DECISIONS.md`) | 92 |
| sets of entries that edit the same lines and must be applied as one | 146 |
| sets of entries that record the same edit under two or more ids (totals over-count by about this many) | 127 |

**The ten owner questions** (`SPEC_CONFLICTS.md` §2, full text in `spec_conflicts/OWNER_DECISIONS.md`): P09-02
(rework duration parity mismatch in live), P09-08 (invalid flow minutes), P10-08 (second control-station load),
Y01-04 (older active vs newer non-active certificate), R12c-12 (Gridiron identity key in the web server), Q08-02
(erasure and call signs), R10-10 (legal hold in retention), R12c-11 (demo key bytes), Y06-02 (certificate bundle
identity), Y07-06 (unpriced-aircraft reason). Two more are shown to the owner without a question: Q06-05 and P05-22.

**The other two reviews, already finished** (not part of the register, but part of what goes to the owner):

- [`BRIEF_RECONCILIATION.md`](BRIEF_RECONCILIATION.md): the owner's brief against the specification, sentence by
  sentence; 199 findings, 52 questions (the first twenty repeated in `PROGRESS.md` as BR-01…BR-20), 727 citations
  checked by program.
- [`BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`](BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md): the per-line economics table
  already exists in the specification (`focus.SnapshotAircraftEconomics`); five owner items BA-1…BA-5; every figure
  recomputed by `evidence/00/economics_addendum/recheck.py` and `spread.py`.

**Known limits of the register** (its own "Limits" section; carry them into the final version): it lists
disagreements, not gaps; recommended readings are proposals; expected error in what was not sent to a final judge
(samples: no standing difference overturned, about 1 in 5 narrowed, about 1 in 9 recommendation changed); line numbers
are those of commit `d6ba4aaa7509`; the cross-difference check does not find everything; totals count duplicate sets
more than once; a tool fault that mis-stored 14 final rulings and 5 third readings was found and repaired, and
`tools/checksaved.py` is run after every round.

---

## 7. Open issues (exact)

### 7.1 Closing-check cases still to reconcile (six open, one to confirm) — the main remaining work

`spec_conflicts/out/consistency/to_reconcile.json` holds 7 cases (the closing commit `2bf8f95` says "Seven cases are
with judges"). The disagreements are about the **wording of corrections that meet in the same lines**; no recommended
reading is in question. The packet builder merges them into 5 families (4 for a final judge, 1 for a third reader
bound by the case's one final ruling); its dry run on 2026-12-12 cut those into packets `rpacket_001`–`003` (final
judge) and `rpacket_004` (bound third reader).

**Checked on 2026-12-12 against the corrections now in force** (`spec_conflicts/register.json`): **six cases are still
open and one (case 5) looks already settled.** The last stored ruling, line 879 of `out/adjudications.jsonl` (id
`SM-01`, `reconciles: ["P15-18"]`), does exactly what case 5 asks: its keep clause now names lines 96–97 and
101–103 and lets P15-18 change line 100. It was probably the first closing-check ruling stored before the session
ended. Confirm that reading in the verification step (8, phase A step 5) and do not send case 5 to a judge again; the
packet builder does not know it is settled (its record of cut packets, `out/adj/`, was not committed) and will cut a
packet for it anyway. For the other six, the text each case objects to is still in the correction in force: P01-20
still says "active policy" (case 1), P16-09 still says "order 14" (case 2), P09-01 still says "OD-22" with no "Q25"
(case 3), P15-17 still leaves the FINAL receipt's owner open (case 4), SL-03 still has no `trigger_kind` while SO-05
threads it (case 6), SO-04 still writes `services.idempotency_key` (case 7).

| # | Differences | What must be decided |
| ---: | --- | --- |
| 1 | SO-07, P01-04, P01-05, P01-20, P06-01, P06-05, P11-10, P12-12 | SO-07 raises open-decision gaps for all three bundles of the policy set (24 gaps); P01-20's new prompt-06 test expects gaps for the planning bundle only (14) — P01-20 must say "policy set". P12-12 is a subset of P06-01 (SAME). SO-07's page-09 edit duplicates P01-04/P01-05 (drop it). Combined texts needed for prompt 06 lines 66, 67, 168, 224, 228–229 and prompt 01 lines 130–131. SO-07's optional INFO for OD-15/OD-17 contradicts P01-04: drop or decide once. |
| 2 | SO-06, P02-14, P06-01, P07-05, P01-05, SO-07, P16-09, SO-02 | P16-09 gives the admission step `incumbent` order 14 (ties with economics); SO-06 fixes economics 14, incumbent 16 — P16-09 must say 16. SO-02 folds into P02-14 (SAME). Prompt 06 rule 9 (lines 107–111) needs one combined text; line 224 shares case 1's text. |
| 3 | P09-01, P09-02 | Both edit prompt 09 lines 174–176 and 442 with different texts ("OD-22" vs "owner question Q25, `04` §8"); P09-01 still refers to an OD-22 row that P09-02 withdrew. Put P09-02's Q25 wording into P09-01. |
| 4 | P15-17, P18-08 | FINAL validation in stage 20 has two owners (P15-17's `orchestrator.plan` already FINAL-validates; P18-08's `validate_executable` runs again; prompt 19 publish a third time). Decide which FINAL receipt counts (Q03-03 points to publish). Bound third reader. |
| 5 | SM-01, P15-18 | SM-01's "keep prompt 18 lines 96–97 and 100–103 as they are" would undo P15-18's line-100 insertion; SM-01's keep clause should read "lines 96–97 and 102–103 (line 100 changes only by P15-18's insertion)". **Looks settled** by the stored SM-01 ruling (line 879): confirm, do not re-judge. |
| 6 | SO-05, P25-10, Q08-08, SL-03, X-MOD-24, P20-02, R12b-02, SO-04 | SO-05 threads `trigger_kind` through `process_week`; SL-03/X-MOD-24 fix `run_closed_weeks(as_of, services, run_key)` in six places with no `trigger_kind`. Either the signature gains `trigger_kind` everywhere SL-03 states it, or SO-05 says how the kind is derived from `run_key`. Combined edits for prompt 25 lines 50 and 51. |
| 7 | SO-04, P25-11, R10-14, SL-03, SP-01, X-CLI-13, P20-02, Q07-07 | SO-04's "services.idempotency_key = …" note contradicts SL-03 (no such field; the key is the argument `run_key`): drop the note, pass the command key as `run_key`. Combined texts for page 10 line 188 and prompt 25 line 54. |

Cases 1 and 2 share differences (SO-07, P06-01, P01-05), and cases 6 and 7 share SL-03, SO-04 and P20-02: the
packet builder merges each pair into one family, which is why 7 cases make 5 families. Each family is ruled as one.

### 7.2 `spec_conflicts/report_facts.json` is not in the repository

`tools/render.py` and `tools/meta.py` read `spec_conflicts/report_facts.json` (next to `units.json`) for the counts and
hand-written texts the ledger does not hold. It lived in the previous session's scratch space and was never committed.
**Measured on 2026-12-12 in a scratch copy:** `consolidate.py render` without it removes the "Settled without a
question, but shown to the owner (2)" section from `SPEC_CONFLICTS.md` and `OWNER_DECISIONS.md`, and rewrites the
README's completeness-pass list from eight passes to three; `meta.py --draft` replaces the status line with a generic
one, drops the completeness and consistency steps from the method text (7,993 → 3,075 characters), most of the
limits (4,888 → 1,131) and the last bullet of the preface. **Re-create it before any render** and
check that a render reproduces the committed pages byte for byte (except what you intend to change). Keys read:

| Key | Read by | Shape and source of the current value |
| --- | --- | --- |
| `date`, `spec_commit` | meta | `"2026-12-11"`, `"d6ba4aaa75095ef674f8a3d517666ab5cae02c31"` |
| `draft_status` | meta (`--draft` only) | the sentence after "Draft (date)." in the committed status line (`report_meta.json` → `status_line`) |
| `preface_extra` | meta | the last bullet of "What this means for the build" (starts "**When the corrections are applied:**") |
| `completeness` | meta, render (README) | list of `{unit, notes, mentions, already, not_a_difference, added}` per pass, in order `SJ, SK, SL, SM, SN, SO, SP, SQ`; added = 12, 5, 2, 3, 1, 7, 2, 0; totals 670 notes, 290 mentions, 203 already, 57 not a difference, 32 added. Per-pass figures: `units/S*/notes_*_result.md` |
| `completeness_extra` | meta | the sentence about `SL-03` at the end of method step 6 |
| `consistency` | meta | `{"text": ...}` — method step 7 after its first sentence, from `report_meta.json` → `method` |
| `limits_extra` | meta | list: the bullets of "Limits" that `meta.py` does not generate itself (sample, tool fault, cross-difference check, totals over-count, completeness passes, silence, orchestrator items) |
| `attention` | render | `[{"id": "Q06-05", "what": ..., "why": ...}, {"id": "P05-22", ...}]` — copy from the committed table |
| `apply_notes` | render | `[{"ids": [...], "note": ..., "from": ...}]` — not yet filled; see 7.3 |

The fastest route: read `meta.py` lines 96–300 and `render.py` lines 103–145 and 1030–1060, write the file from the
committed `report_meta.json` and pages, run `meta.py --draft` and `consolidate.py render` into a scratch copy, and diff.

### 7.3 The notes for whoever applies the corrections are not yet printed

The last judges' remarks about correction texts were checked against the entries and the files
(`out/consistency/applynotes_26.json`: 46 remarks — 17 HOLDS, 22 SETTLED, 4 DOES_NOT_HOLD, 3 NEW_DIFFERENCE;
`applynotes_27.json`: 7 — 3 HOLDS, 3 SETTLED, 1 DOES_NOT_HOLD). The 20 that HOLD are meant to be printed in the
entries and listed at the end of `CORRECTIONS.md` through `report_facts.json` → `apply_notes`; today `CORRECTIONS.md`
has no such list. Re-check the 20 against the entries as they stand after 7.1 (a reconciling ruling can settle a
remark). The three NEW_DIFFERENCE remarks were checked on 2026-12-12 and are already covered: P15-17/P18-08 is
case 4 above; the OD-20 labelling is recorded as P01-01 and WB-34; the missing `pools` payload section is inside an
existing entry on snapshot payload section names (P06-02).

### 7.4 Notes written in the closing check were read by the orchestrator only

The eighth completeness pass (`SQ`) found nothing, but the closing notes of the checkers and judges of the closing
check came after it (the register's limits say so). When the 7.1 rulings are in, run one more completeness pass
(instructions §8) over those notes and over the notes the 7.1 judges return. **Tool caveat:** `notes.py build` reads
the run journals of the previous session (`SC_RUNS_DIR`) and `notes.py chunks` tracks what was handed out in
`out/notes/given.txt`; neither is in the repository. Work from `out/reader_notes.txt` instead (6,628 lines, one
`#### <run> <label>:<batch>` header per note, ordered by run id, not by time): the closing check's checkers wrote under
the labels `clusters` and `letters` (their answers are the top-level `out/consistency/clustersv_*.json` and
`lettersv_01.json`), and `units/SQ/notes_26_*`/`notes_27_*` show what the last pass already covered. If the pass finds
nothing, say so in the limits; if it finds something, record it as unit `SR` and read it like `SP`.

### 7.5 Stale text in the execution register

- `PROGRESS.md` "Last session (2026-12-11)" says "89 units of reading" — the register used 101. Its "Next" line ("finish the list
  of differences") predates the closing check.
- `STATUS.json` stage 00 `remaining_gaps[0]` says the register is "being completed".
- `evidence/00/REPORT.md` section 4 names the register as the list A-07 asked for but records no final state.
Update all three when the register is finished, not before.

### 7.6 Smaller items

- `sc.py status` shows `X-FIX` as `swept-PARTIAL`; that is expected — `X-FIX2` covers what it did not reach.
- `consolidate.py merge` prints 869 / 52 (raw groups before rulings); the rendered page says 858 / 63 (after rulings,
  folds and splits). Quote the rendered numbers.
- `units.json` defines 69 units; the remaining unit ids exist only as folders under `units/`. Not a defect, but do not
  count units from `units.json`.

---

## 8. Remaining scope, in order

### Phase A — finish the register (no specification file changes)

1. **Set up.** Branch from `claude/friendly-dirac-tg7fyd`. Run the checks of section 12; all must match.
2. **Re-create `report_facts.json`** (7.2). Prove a render in a scratch copy reproduces the committed pages. Commit it.
3. **Cut the packets:** `python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py reconcile-select --dry`
   (expect 4 final-judge families and 1 bound third-reader family), then without `--dry` (add `--recut` if it reports the
   families as already cut). Output: `spec_conflicts/out/adj/rbatch_00N.json` and `rpacket_00N.txt`.
   First confirm case 5 (SM-01/P15-18) is settled as 7.1 says; if so, leave its packet unsent and say so in the notes.
4. **Rule.** One reconciling judge per packet, with `METHOD_READER_INSTRUCTIONS.md` §12 verbatim. The bound
   third-reader packet (case 4, P15-17/P18-08) gets the last variant printed at the end of §12: the reader may not
   change a difference that carries a final ruling, stores with `--third`, and writes "ESCALATE CASE n" when only a
   change to the final ruling would settle it — then a final judge takes the case. Each judge saves every case with
   `consolidate.py adjudicate <file>` before moving on. Cases 1+2 and 6+7 arrive as one family each; rule each family
   in one packet.
5. **Verify the rulings.** `python3 …/tools/checksaved.py` (exit 0: every ruling stored under the report it was
   written on). Then a small confirming check limited to the differences these rulings changed: the letter check
   (§11.2) and the cluster check (§11.3) on them and on every entry that edits the same lines. The closing check was
   built this way: keep a render from before the rulings (OLD) and one after (NEW) — each a folder that holds
   `spec_conflicts/register.json`, i.e. a `render` destination — run `consist.py archive round3` to move the closing
   check's files into `out/consistency/round3/`, then `consist.py round2 round3 OLD NEW` (writes `changed.json`,
   `requests_r4.json` with the cases to check again, and the letter chunks of the changed differences only), give the chunks to checkers with §11.2/§11.3 verbatim, and `consist.py collect`.
   Anything that still disagrees goes back to a judge; stop after a round with no disagreement. Read `consist.py`
   lines 390–470 first: the archive and round2 steps move and write files, so try them in a scratch copy.
6. **Completeness pass** over the notes written since `SQ` (7.4).
7. **Apply notes** (7.3) into `report_facts.json` → `apply_notes`.
8. **Render the finished register.** `python3 …/tools/meta.py` (without `--draft`), then
   `python3 …/tools/consolidate.py render focus-app/docs/execution`. Read the diff; check the main page's counts against
   `consolidate.py reliability` and `sc.py recheck` (must still report all quotes standing).
9. **Update the execution register** (7.5): `PROGRESS.md` (last session, measured, next), `STATUS.json`,
   `evidence/00/REPORT.md`. Commit with a message that says what is in and what is not; push; open a PR to the
   integration branch.

### Phase B — hand the owner one list

Post in one message (or one Claude Doc if the owner asks for a document) the decisions that only the owner can make,
each with the default in force: the 10 register questions (§2 of `SPEC_CONFLICTS.md`) and the 2 shown without a
question; BR-01…BR-20 (the other 32 brief questions only on request); BA-1…BA-5; the release question itself ("release
the build now, following the recommended readings and defaults, or correct the specification first?"). Mention that 92
settled questions can be overruled (end of `OWNER_DECISIONS.md`). Record every answer verbatim and dated in
`OWNER_REQUIREMENTS.md` Part 3 and as an A-decision in `DECISIONS.md`.

### Phase C — correct the specification (only if the owner says so, in their own words)

A-07 point 6: the owner decides what is corrected; this build edits no specification file without that. If told to
correct: work file by file from `spec_conflicts/corrections/<file>.md`, in line order, applying every "apply together"
set once and every duplicate set once; after any YAML edit run `python tools/schema_tool.py check` and `generate`
(quote any replacement text containing ": "), never hand-edit generated files; run `tools/verify_sql_server.sh`; after
each file, `sc.py recheck` to see which entries are closed. One PR per coherent group of files.

### Phase D — owner release, then stage 01

When the owner releases the build: record the release (A-decision), set the register's status, and start
`prompts/01_PROGRAM_SETUP_AND_POLICY_REGISTRY.md`, following for every stage the recommended reading of each
difference that touches it and the defaults in force, each recorded in `DECISIONS.md` as a default. A stage whose gate
cannot pass as written (`CANNOT_PASS.md`) stops and reports; it never weakens the gate.

---

## 9. How to build, run and test

All commands from the repository root. Standard-library Python 3.12 for the ledger tools; `pyyaml` for the schema tool.

```bash
# Specification baseline (must hold before and after the review; the review changes no spec file)
pip install pyyaml
python tools/schema_tool.py check                    # OK: 186 tables, 2304 columns
python tools/schema_tool.py generate --check --strict
python tools/economics_seed.py --check               # sql/seed/01_airline_economic_proxy.sql is current
git diff --stat d6ba4aa HEAD -- . ':!focus-app'      # must print nothing

# Full SQL install and tests on a disposable SQL Server 2022 (never a shared server: it drops the database)
docker run -d --name focus-mssql -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD='<disposable>' -p 14333:1433 \
  mcr.microsoft.com/mssql/server:2022-latest
SQLCMD="docker exec -i focus-mssql /opt/mssql-tools18/bin/sqlcmd" FOCUS_VERIFY_PASSWORD='<disposable>' \
  tools/verify_sql_server.sh                         # SQL test files 01-12 pass; baseline log: focus-app/evidence/00/

# The register
T=focus-app/docs/execution/spec_conflicts/tools
python3 $T/sc.py status          # per unit: reports, second readings, refuted; TOTAL 1471 1471 1411 60 27
python3 $T/sc.py recheck         # 1411 entries, every quote still stands at its lines
python3 $T/consolidate.py merge  # counts by class and matter (raw groups)
python3 $T/consolidate.py reliability
python3 $T/checksaved.py         # every stored ruling under the id it was written on
python3 $T/meta.py [--draft]     # writes spec_conflicts/report_meta.json (needs report_facts.json, 7.2)
python3 $T/consolidate.py render focus-app/docs/execution   # re-renders SPEC_CONFLICTS.md and spec_conflicts/*
python3 $T/census/X-SET.py       # any census can be re-run
python3 -I focus-app/evidence/00/economics_addendum/recheck.py   # economics figures, exit 0
```

`SC_SPEC` overrides where the tools look for the specification (default: the nearest folder above them that holds
`AGENTS.md` and `prompts/`). Before trying anything that writes (render, meta, reconcile-select), work in a scratch copy
of the repository first.

CI: `.github/workflows/verify-spec.yml` runs the schema checks and the SQL Server install on every push and PR. No
application CI exists yet (`.github/workflows/focus-app-ci.yml` arrives with stage 01, A-05).

---

## 10. Conventions

- **Owner's words verbatim, dated.** Every ruling goes into `OWNER_REQUIREMENTS.md` Part 3 in quotes, and into
  `DECISIONS.md` as `A-NN` with question, decision, alternatives, why, affected files and spec ids. A default is
  recorded as a default, never as an owner decision.
- **Ids.** A difference keeps the id of the first report that found it (`<unit>-NN`; `-V<n>` suffix for one added by a
  second reader). App decisions `A-NN`; brief questions `BR-NN`; economics items `BA-N`; specification ids `D-`, `OD-`,
  `DEC-`, `R-`, `X-`, `C…`, `A…` (acceptance) belong to the specification. (The second-reader suffix looks like
  `Q02-V01`.)
- **Rendered files are never hand-edited.** Change the ledger, the rulings or `report_facts.json`, then re-render.
  Hand-edits are lost at the next render.
- **Save as you go.** Every finding, verdict and ruling is stored through the tools the moment it exists; commit and
  push at each milestone ("Conflict register: …" checkpoints). A judge's work folder is scratch; only stored rulings count.
- **Writing for the owner.** The `plain` field and owner questions use plain words: no file names, line numbers or
  programming words; choices spelled out (a) … (b) …; one default in force that withholds rather than guesses.
- **Commits and PRs.** Branch from the integration branch; PRs target `claude/friendly-dirac-tg7fyd`; commit messages
  say what changed and what did not ("No specification file is changed."); PR bodies carry the attribution lines
  required by the session.
- **Language.** Plain, complete sentences; measured numbers with the command that produced them; no claim of an
  install, review or acceptance that did not happen (`live_verified` is false everywhere).

---

## 11. Pitfalls

1. **Editing the specification.** Nothing outside `focus-app/` may change without the owner's words (A-01, A-07).
   `git diff --stat d6ba4aa HEAD -- . ':!focus-app'` must stay empty until then.
2. **Re-rendering without `report_facts.json`** silently drops sections (7.2).
3. **"A" and "B" belong to one report.** Two reports of one difference often label the sides the other way round. A
   ruling must carry the id of the report it was written on; never move a ruling to another id. This exact fault
   corrupted 19 rulings once; run `checksaved.py` after every round.
4. **The last line wins.** In `adjudications.jsonl` and `third_readings.jsonl` the last line for an id is in force;
   appending is how a ruling is replaced. Never delete or reorder lines.
5. **Scratch output is not ignored by git.** `consolidate.py` writes `spec_conflicts/out/register.json` and
   `out/adj/`; `notes.py` writes `out/notes/`. Earlier checkpoints did not commit them. Use explicit `git add` paths.
   The flip side: state the previous session kept only in scratch (`report_facts.json`, `out/adj/` with its record of
   which packets were cut, `out/notes/given.txt`, the run journals) is gone. Decide deliberately what to commit this
   time so the next agent does not meet the same gap; `report_facts.json` must be committed.
6. **Shared edits.** 146 sets of entries edit the same lines and must be applied as one; 127 sets are the same edit
   under several ids. Whoever applies corrections works from the per-file pages in line order.
7. **Usage limits.** The first checking run died at the weekly usage limit and lost everything not on disk (A-08).
   Keep packets small (3–4 cases per reconciling judge), save after every case, and commit at each milestone.
8. **Judges read the specification, not `focus-app/`.** The reader instructions forbid reading or citing
   `focus-app/`; keep it that way so the register cannot cite itself.
9. **The brief is not the specification.** Differences between the owner's brief and the specification belong in
   `BRIEF_RECONCILIATION.md`, not the register; a recorded owner decision stays in force until the owner changes it
   (A-02).
10. **Unknown stays unknown.** Defaults in force withhold work or report UNKNOWN; they never fill a missing value.
11. **`main` is stale.** Base everything on the integration branch.
12. **The project rule for two reference pages** is "report both (file and line) and stop": that is why 110 entries are
    listed in `REFERENCE_PAGES.md` and why the build cannot proceed on them without the owner's release.

---

## 12. Checks run while writing this page (2026-12-12)

| Command | Result |
| --- | --- |
| `python tools/schema_tool.py check` | `OK: 186 tables, 2304 columns` |
| `python tools/economics_seed.py --check` | current |
| `git diff --stat d6ba4aa HEAD -- . ':!focus-app'` | empty — no specification file changed |
| `sc.py status` | 101 units; TOTAL 1471 reports, 1471 second-read, 1411 not refuted, 60 refuted, 27 added by second readers |
| `sc.py recheck` | 1411 entries checked; every quote still stands at its lines |
| `consolidate.py merge` | 921 groups (869 not refuted, 52 refuted), 101 needs owner before rulings, 0 unjudged |
| `checksaved.py` | 879 final and 775 third rulings stored, 0 under a wrong id |
| `consolidate.py render` and `meta.py --draft` (scratch copy) | 858 stand (10 owner, 594 behavior, 254 editorial), 63 refuted — and the losses listed in 7.2 |
| `git diff --stat` of the two unmerged session-branch heads against their merged counterparts (`fbd8e71`↔`15474bf`, `bd171d9`↔`6f025a8`), `focus-app/` | empty — nothing missing from the integration branch |
| `consolidate.py reconcile-select --dry` then without `--dry` (scratch copy) | 4 final-judge cases + 1 bound third-reader case → `rpacket_001…004` |
| `out/consistency/to_reconcile.json` | 7 cases, listed in 7.1 |
| corrections in force (`register.json`) against each case's complaint | cases 1, 2, 3, 4, 6, 7 still open; case 5 already reflected in the stored SM-01 ruling |
