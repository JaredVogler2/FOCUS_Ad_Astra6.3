# Dependencies, repairs and parts at the pre-shift cut

Synthetic evidence captured December 13, 2026. The [six-line acquisition](cut.jsonl) promoted a source snapshot at 09:40 UTC on October 26. It has no authority to dispatch work. The single run used the pre-shift roster policy and preserved missing evidence. This check stops at the job graph.

## What a crew lead can trace

* [Line 1303](line-1303.json) has two independent repairs. NC3 and PU3 each hold ROOT3. Their demo defect origins are PROD-A and SUPPLIER-DEMO.
* [Line 1304](line-1304.json) carries forward 60 minutes on ROOT4. Its early start is visible. The remaining work still waits for PRE4, which has an October 28 earliest date.
* [Line 1305](line-1305.json) has a missing part on CHILD5. The cut cannot yet see a later receipt. The same restriction reaches ROOT5 and then [NEXT5](next5.json). The job drilldown shows the source of the delay. An executable plan needs the receipt.
* [Line 1306](line-1306.json) has no such shortage in the base data. The separate unresolved-used-on variant preserves record 50502 and restricts the four open jobs on that aircraft. See [SQL comparisons](projections.jsonl).

[Topology counts](counts.json) show four template rows, two rework edges and zero cycles. Template absent, predecessor absent, bridged, duplicate, hard/advisory conflict and concurrency counts were all zero in the base cut. The tests below exercise each of those branches. The [reviewed corrections](../../docs/execution/spec_conflicts/corrections/prompts_11_PRECEDENCE_REWORK_AND_PARTS_md.md) define the split between job links and phase edges, and the separate 1306 variant.

## Test results

| Case | Expected | Observed |
| --- | --- | --- |
| A25 | Respect side, lag, predecessor, line and completion evidence | All four signed equations passed. Missing predecessor raised PREDECESSOR_UNRESOLVED. Open cycles quarantined with edges intact. A completed anchor broke the active cycle. Live concurrency without approved semantics quarantined both ends. |
| A26 | Continue unfinished work with its dependencies | ROOT4 retained 60 minutes, the PRE4 edge and both continuation and sequence diagnostics. FF constrained closure. |
| A27 | Retain each distinct repair | Both repairs held ROOT3. Duplicate NEO evidence added no third dependency. Started-root continuation and closure cases resolved to FS and FF. |
| A28 | Resolve repair ancestry without guessing | Conflicting roots, cycles and incompatible chains quarantined. Reopening a completed root gated its hard successors. |
| A29 | Apply shortages to the correct chain | Record 50501 limited CHILD5 and ROOT5. The latest of multiple floors controlled. Missing dates blocked both purposes. An unresolved link stayed on its own aircraft. |
| A30 | Keep forecasts distinct from receipt evidence | All 13 part vectors below passed with the expected precision, reason, forecast and readiness values. |
| A209 | Never weaken a mandatory dependency | Mixed Y and N rows produced one hard edge with both source references. |
| A229 | Preserve duplicate decisions in any order | Both permutations recorded EDGE_HARDNESS_DUPLICATE. Recaptures with the duplicate produced identical payloads. |
| A230 | Bridge only eligible missing tasks | The examples retained hard lag 15 and binding lag 30. An advisory path stayed advisory and a non-composable type produced a diagnostic. |
| A231 | Revoke earlier receipts on reopening | Reopened work lost executable status. Forecast waited for the later of its date and the reopen time. |
| A232 | Propagate hard prerequisites and partners deterministically | Twenty seeded input shuffles matched byte for byte. A blocked concurrency partner blocked its dependent. Twenty-five random cyclic networks matched a separate repeated-scan calculation. |

## Release evidence

The [test vectors](../../tests/unit/test_parts.py) use 10:00 UTC on October 26, 2026. Dates use America/New_York. Times below are UTC. A conditional or revoked time permits forecasting only. Confirmed future receipts are still time bounds.

| Input | Expected status and instant | Observed |
| --- | --- | --- |
| Oct 27 date only | Conditional Oct 28 04:00 | Conditional Oct 28 04:00 |
| Oct 20 date only | Conditional Oct 21 04:00 | Conditional Oct 21 04:00, past date flagged |
| Oct 31 date only | Conditional Nov 1 04:00 | Conditional Nov 1 04:00 |
| Nov 1 date only | Conditional Nov 2 05:00 | Conditional Nov 2 05:00 |
| ETA Oct 27 18:15:20 | Conditional Oct 27 18:16 | Conditional Oct 27 18:16 |
| Received Oct 25 15:00:30 | Confirmed Oct 25 15:01 | Confirmed Oct 25 15:01 |
| Deleted Oct 25 12:00 | Confirmed Oct 25 12:00 | Confirmed Oct 25 12:00 with deletion reason |
| Future receipt already observed | Confirmed Oct 27 16:00 | Confirmed Oct 27 16:00 |
| Received then reopened, Oct 27 date | Revoked Oct 28 04:00 | Revoked Oct 28 04:00 |
| Reopened Oct 26 09:07:30 after 08:00 ETA | Revoked Oct 26 09:08 | Revoked Oct 26 09:08 |
| Reopened without date | Unknown, no floor | Unknown, blocked |
| No date and no event | Unknown, no floor | Unknown, blocked |
| Late observation of Oct 27 receipt | Conditional Oct 28 04:00 | Conditional Oct 28 04:00 |

## Scale and exact storage

[The component trial](scale.py) generates 7,501 jobs per aircraft, of which 3,000 are complete. Each line sees the same native identifiers. Four predecessor distances yield 29,989 template rows. It checks every line, every precedence pair, the full order and the effect of an unreceived part on one first-open job. Exactly 4,501 jobs became conditional on that line. No other line changed.

| Aircraft | Jobs | Dependencies | Census, s | Graph, s | Propagate, s | Peak before encoding, MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [1](scale-1.json) | 7,501 | 29,989 | 0.082 | 0.513 | 0.084 | 54.3 |
| [10](scale-10.json) | 75,010 | 299,890 | 0.983 | 3.624 | 0.133 | 219.6 |
| [50](scale-50.json) | 375,050 | 1,499,450 | 5.489 | 16.364 | 0.585 | 1,047.5 |
| [50-repeat](scale-50-repeat.json) | 375,050 | 1,499,450 | 5.472 | 12.825 | 2.949 | 916.1 |
| [100](scale-100.json) | 750,100 | 2,998,900 | 10.419 | 27.211 | 4.987 | 1,743.4 |
| [150](scale-150.json) | 1,125,150 | 4,498,350 | 18.938 | 42.465 | 7.508 | 2,371.6 |

The first 50-line build preceded reductions in sorting, evidence duplication and transient allocation. The second produced the same SHA-256 of the job order. Separate test runs shared the host, so elapsed differences include contention. The graph timings exclude verification and encoding.

The [second 50-line trial](scale-50-repeat.json) also encoded all 1,499,450 links in 4.08 seconds. Exact JSON for those links fell from 1,248,486,351 to 44,998,644 bytes, a 96.4% reduction. Both forms use the same separately stored topological order. Every decoded edge, including source lineage, matched its original canonical bytes in batches of 4,096. Peak memory through verification was 1,138 MiB. The trial deliberately repeats a common template. Unique rules save less. This size reduction applies only to the dependency section. Full cut, placement, validation, publication and display timing remain open.

## Reproduction and SQL

The five named suites passed 95 tests. The offline run had 1,676 passes and 24 skips. On disposable SQL Server 2022 all 13 scripts installed, 147 repository tests passed and 66 further integration tests passed. [SHA-256 manifest](SHA256SUMS) covers the saved observations.

The graph SQL integration tests compare 19 parent jobs, two repair links, one release milestone and one or two shortage rows. Both manifests verified. A confirmed milestone without a receipt time produced SQL error 547. Five read-only source diagnostics ran against the synthetic replica. The integration setup supplies the two mandatory inspection flags from demo buyoffs to satisfy the job foreign key. Ordinary revision 5 snapshots defer SQL job and repair rows until stage 12 provides those flags. That stage must also test the phase and edge rows. The SQL storage load at the end of the rehearsal uses one aircraft and measures a different path.

```bash
. .venv/bin/activate
python -m pytest -q tests/unit/test_graph_topology.py tests/unit/test_bridging.py tests/unit/test_rework.py tests/unit/test_parts.py tests/unit/test_propagation.py
python -m pytest -q --tb=short
bash tools/rehearse_sql.sh 1
export FOCUS_ROLE=source FOCUS_RUNTIME_DIR="$(mktemp -d)"
python -m focus.cli acquire --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T09:40:00Z --idempotency-key gate-11 > /tmp/focus-cut.json
sid=$(python -c 'import json;print(json.load(open("/tmp/focus-cut.json"))["snapshot_id"])')
for n in 1303 1304 1305 1306; do python -m focus.cli snapshot-graph --snapshot "$sid" --line "$n" --json; done
python -m focus.cli snapshot-graph --snapshot "$sid" --job 1305/DEMO-1305-NEXT5 --json
for n in 1 10 50 100 150; do PYTHONHASHSEED=0 python -m evidence.11.scale "$n"; done
PYTHONHASHSEED=0 python -m evidence.11.scale 50 --verify
python tools/check_imports.py
python tools/generate_census_fixture.py --check
python tools/write_source_queries.py --check
python -m ruff check .
python -m ruff format --check focus tests evidence/11
python -m focus.cli status
```

## Workplace checks

Manufacturing engineering must approve concurrency semantics (OD-07) and the rework producer and origin rules (OD-08). Supply chain must verify part event authority, revisions and observation clocks. The local rehearsal uses only synthetic data. No production connection or dispatch took place.
