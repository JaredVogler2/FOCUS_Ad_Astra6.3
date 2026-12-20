# Stage 30 CI recovery

All cited work is synthetic. The [last observed green revision](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/actions/runs/50634886324) in this interval was `93731f3`, with 18 successful checks across push and PR. The [reviewed failures](failed_jobs.json) retain job identifiers, test names and test counts from the GitHub Actions logs. The two failed checks per revision were separate push and PR runs of the same job.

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
