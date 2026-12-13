# Faster assembly of validated schedules

The scheduler used to project the winning evaluation a second time after its PATH validation. This duplicated the crew evidence, segment assignments, duty records, job dispositions, aircraft outcomes and decision digest. It also encoded and hashed every new candidate once before construction and again after field normalization.

The [optimizer](../../../focus/engine/max/optimizer/orchestrator.py) now checks the winning PATH against the same snapshot, purpose, mode, objective and validation receipt before reusing its immutable decisions. A solver rollback restores the prior winner and its PATH together. The [final projection](../../../focus/engine/projections.py) supplies a new receipt and identity. The [candidate constructor](../../../focus/contracts/planning.py) validates and normalizes all fields, then computes the new digest once. Supplied IDs and digests are still checked on external construction and readback. The independent validator separately reconstructs both hashes at every PATH and FINAL check.

## Measured effect

The [paired measurements](paired.json) use one synthetic aircraft with 4,688 released jobs, 10,248 phases, 22,004 edges and all shortage estimates present. To exercise the large-fleet wire format at this size, both variants use the standard framed candidate codec with its job threshold lowered only for the comparison. The control repeats the winning projection and hashes the unsigned payload before calling the regular constructor. Each purpose runs twice in opposite orders. Every time below is in seconds, shown as control → revised.

| Purpose and order | Complete solve CPU | Complete solve elapsed | Final assembly elapsed |
| --- | ---: | ---: | ---: |
| Forecast, control first | 21.740 → 20.096 | 21.748 → 20.132 | 3.385 → 1.030 |
| Forecast, revised first | 13.186 → 11.387 | 13.209 → 11.440 | 1.569 → 0.465 |
| Executable, control first | 3.484 → 2.760 | 3.485 → 2.761 | 0.633 → 0.190 |
| Executable, revised first | 3.357 → 2.712 | 3.359 → 2.713 | 0.709 → 0.187 |

Final assembly took **69.6–73.6% less elapsed time**. Complete solve CPU fell 7.6–13.6% for the forecast and 19.2–20.8% for the executable. The shared host showed substantial variation between forecast pairs. Peak RSS across the process, including setup and both variants, was 315,996 KiB.

All runs accounted for every job. The forecast produced 6,283 assignment segments and 8,306 duties. The executable produced 608 segments and 944 duties. The candidate SHA, decision digest and canonical digest over the candidate, FINAL receipt, accepted moves and retained PATH records matched within each purpose. Both search paths were validated on each solve with no rejections. All required final checks ran or were vacuous, with zero violations and zero required skips.

These measurements include fresh engine context construction, both scheduling passes, projection and independent validation. The algorithm clock is fixed to keep the serialized receipts comparable. The driver measures CPU and elapsed time separately with real clocks. The optional solver and improvement moves are disabled. Acquisition, storage, publication, display and production data are outside the comparison. This test does not establish a fleet deadline.

## Reproduce

From the application root, use the verification environment to run the [comparison](compare.py) and [candidate tests](../../../tests/unit/test_candidate_seal.py).

```sh
PYTHONHASHSEED=42 .venv/bin/python -B -m evidence.30.candidate_next.compare > /tmp/candidate-next.json
.venv/bin/python -m pytest -q tests/unit/test_candidate_seal.py tests/unit/test_plan_projection.py \
  tests/unit/test_domain_plans.py tests/unit/test_validation_coverage.py \
  tests/integration/test_path_rejection.py tests/integration/test_economic_steering.py \
  tests/integration/test_plan_repair.py tests/integration/test_plan_wire.py \
  tests/bench/test_solver_fallback.py
```
