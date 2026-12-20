# Stage 30 CI recovery

All cited work is synthetic. The [last observed green revision](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50634886324) in this interval was `93731f3`, with 18 successful checks across push and PR. The [reviewed failures](failed_jobs.json) retain job identifiers, test names and test counts from the GitHub Actions logs. Repeated failures on a revision correspond to independent push and PR runs.

| First observed | Cause | Correction |
| --- | --- | --- |
| [50065a7](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50634963036/job/156242012301) | After 5,623 passes and 169 skips, the separate edge study called a checked projection with two arguments. Its constructor now expected a layout. Six historical experiments used the old interface at seven call sites. | [Derive the layout](../../../focus/data/projections.py) from the active catalog revision and manifest table. The caller cannot choose the layout. Preserve the SQL catalog match, row order, digest, count and EOF checks. A regression test rejects a supplied layout and a damaged digest. |
| [736ceb8](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50636635486/job/156247241172) | The offline work guard read a planning key outside the registered authority. This failed the policy test before the edge suite ran. | The simulator and scoring lab use the existing optimizer budget, repair and neighborhood readers, and the solver module exposes its configured setting. Local rechecks also caught duplicate graph and cutoff lookups in the later template experiment. Moved those reads to the graph and pipeline authorities. |
| [3d5a78c retry](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50639670142) | GitHub refused hosted jobs at startup, citing account billing or spending limits. Further checks including [ae327df](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50643576970) were also blocked before execution. | The account owner controls hosted capacity. Preserve earlier test failures and run the synthetic checks locally. Hosted verification remains outstanding. |

On clean `45e0c5c`, before the corrections, [local checks](local-45e0c5c.json) used the locked Python environment, the verified actionlint 1.7.7 Linux release and the workflow's policy, schema and fixture commands. Actionlint, lint/imports, policy verification, schema and the fixture pipeline passed. Native formatting failed at startup because the Rust 1.90.0 installation lacked rustfmt. Adding that toolchain component and starting in a new output directory allowed formatting, offline compilation of the locked crate, 195 tests and six full-decision Python/native comparisons to pass. Only the demo cases exercised 20 moves. Other cases are deliberate zero-move controls. No hosted or scale speed result is implied.

The first local correction run passed 109 tests with one policy failure on the relationship map. The next run passed the dense projection test but found a second policy consumer of the repair limit in the simulator. The full corrected selection below passed 199 tests. Another 74 checks passed over the scoring experiment, resident source and initial readiness boundaries. The new synthetic CI command passed 43 checks. The groups overlap. No registry or independent validation rule was relaxed. Historical fixtures and their recorded hashes remain unchanged.

From `focus-app/` with locked dependencies, run

```sh
python -m ruff check .
python tools/check_imports.py
python -m pytest -q --tb=short tests/unit/test_policy_registry.py tests/scoring_lab/test_work_guard.py evidence/30/edge_next/test_edges.py tests/unit/test_projection_stream_check.py tests/unit/test_template_pair.py tests/integration/test_template_admission.py tests/bench/test_solver_fallback.py tests/bench/test_compare_decodes.py
python -m pytest -q -p no:cacheprovider tests/scoring_lab/test_experiment_admission.py tests/unit/test_readiness.py tests/unit/test_template_reuse.py tests/unit/test_policy_registry.py::test_every_key_has_one_consumer_module_that_reads_it tests/unit/test_initial_readiness.py
python -m pytest -q -p no:cacheprovider evidence/30/recheck evidence/30/verified_refresh evidence/30/resident_cut evidence/30/scale_recheck evidence/30/readiness_only evidence/30/ci_recovery
```

Run the remaining [repository workflow](../../../../.github/workflows/focus-app-ci.yml) on the corrected checkout. The tests here are a focused recovery record. The full local and hosted gates remain separate.

## Hosted recovery and dispatch regression

GitHub resumed the hosted runs. Both events for [ae926e0](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50644397091/job/156271589565) completed 16 checks successfully, including UI, disposable SQL Server and native parity. The two unit/integration jobs failed the same [existing wire-change test](../../../tests/integration/test_dispatch_replay.py). The same failure recurred on [82bfd92](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50645331903/job/156274532688) and [a8dc6cd](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50645684631/job/156275637708). Each recorded 5,734 passes, 171 skips and that one failure before subsequent evidence steps.

The [reader](../../../focus/data/snapshot_store.py) correctly rejected a changed compressed member. It also closed an isolated reader, so its next read returned `ROLE_MISMATCH` before checking that the requested snapshot was now out of scope. A local reproduction confirmed the order. An isolated rebuild mismatch now discards **both** current and original snapshots. A retry must authenticate the same caller and read the scoped bytes anew. A changed process, thread, role, mode, scope, policy set, connection factory, SQL catalog or payload limit closes the reader. An active resident cycle still evicts its saved cut and closes on any read error. Board dispatch aborts on the first failure and closes in all cases. No previous permission decision survives.

The original test passed without changes alongside ten new retry and authority checks. Reproduce from `focus-app/` with

```sh
python -m pytest -q --tb=short tests/integration/test_dispatch_replay.py -k 'scoped_sql or isolated'
PYTHONHASHSEED=2136 python -m pytest -q --tb=short tests/integration/test_dispatch_replay.py tests/integration/test_scoped_sql_payload.py tests/integration/test_cycle_replay.py tests/integration/test_resident_binding.py tests/integration/test_dispatch_accepted.py tests/integration/test_paired_replay.py tests/bench/test_benchmark_session.py
```

## Hosted recovery on December 20

All [18 check records](green-063fd09.json) on `063fd09` completed successfully, including the two previously failing unit and integration jobs [156284031392](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50648363419/job/156284031392) and [156284045291](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50648367678/job/156284045291). GitHub's check-run metadata binds each status, job URL and time to the tested head. No private logs are included. This verifies the hosted correction at that revision. Newer checkpoints require separate results and a successful job can still contain skipped tests.

## Local historical suite and corrected rerun

The full local `45e0c5c` unit and integration step finished with 5,817 passes, 67 skips, three failures and one setup error. Two failures were the earlier policy reader and dispatch replay defects. Local sandbox socket restrictions also prevented the manager browser test and the simulated TLS adapter server from starting. The [four-test recheck](recheck-1580252.json) used clean `1580252`, the locked browser and loopback servers. All four passed in 38.29 seconds. The TLS adapter test uses a local fake service. No provider or company connection was made.

```sh
python -m pytest -q --tb=short -p no:cacheprovider -o junit_family=legacy \
    tests/bench/test_benchmark_display.py::test_manager_browser_verifies_table_and_signed_binding \
    tests/unit/test_explanations.py::test_bcai_adapter \
    tests/integration/test_dispatch_replay.py::test_scoped_sql_rereads_digest_and_rejects_wire_change \
    tests/unit/test_policy_registry.py::test_every_key_has_one_consumer_module_that_reads_it
```

## Hash seed and the environment boundary

Both hosted unit and integration jobs on `995cec8` (156300907685 and 156300888239) and `47926ff` (156302083878 and 156302068627) failed. The reviewed logs for the first pair and 156302083878 show a single failure after 5,800 passes and 171 skips. `test_settings_allowlist_is_the_only_env_reader` found a direct read of the interpreter's startup seed in the offline journal. Reproduced that failure on `6708ede` before editing. The [config reader](../../../focus/config.py) now supplies this provenance separately from deployment settings. The [journal](../../../focus/simulation/budget_checkpoint.py) still binds the declaration on creation and resume, rejects changed seeds and fails closed on invalid declarations. A missing or random declaration provides no proof of a fixed interpreter seed. The serial matrix already running on clean `995cec8` uses an explicit seed. Keep its inputs and all results tied to that checkout.

Run the boundary check with the study, restart and malformed input tests from `focus-app/`. No exemption was added to the boundary test. Hosted reruns must be checked on the new SHA.

```sh
ruff check .
python tools/check_imports.py
python -m pytest -q --tb=short tests/unit/test_settings.py tests/integration/test_budget_checkpoint.py tests/integration/test_search_budget.py tests/unit/test_budget_study.py
```
