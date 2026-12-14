# Faster reads of published plans

The [strict candidate reader](../../../focus/validation/decode.py) binds each assignment and duty schema once per array or bounded batch. The worker checks every row, retains domain constructor checks and reuses at most 1,024 checked time strings per array or batch. The cache ends with that read. Independent validators still receive their own inputs. The optimization changes neither the wire representation nor the signature and hash requirements.

[Recorded samples](receipt.json) · [Driver](compare.py) · [Mutation tests](../../../tests/unit/test_plan_record_readers.py)

| Candidate | Assignments | Duties | Previous median CPU ms | Revised median CPU ms | Reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| Executable, ordinary JSON | 693 | 1,057 | 218.702 | 138.093 | 36.9% |
| Executable, framed | 693 | 1,057 | 229.152 | 172.830 | 24.6% |
| Forecast, ordinary JSON | 1,164 | 1,734 | 317.156 | 216.288 | 31.8% |
| Forecast, framed | 1,164 | 1,734 | 344.130 | 258.074 | 25.0% |

Two synthetic aircraft had 860 released jobs. The driver ran one warmup and six timed pairs per representation, alternating order. It forced the framed representation on small inputs to exercise the full-density reader. Both implementations decoded exactly the same candidate bytes per pair. External IDs, complete typed plans, assignments, duties, decision digests and recomputed hashes all matched. The [separate tests](../../../tests/unit/test_plan_record_readers.py) also compare invalid rows, malformed nested fields and crew diagnostics through direct reads and split batches.

These times cover strict in-memory candidate decoding including canonical checks and hashing. Building a schedule, SQL access, validating constraints and signing are outside this timer. The [23,176-job SQL trial](../double_sql/README.md) used the previous decoder. This change needs a new cycle to establish end-to-end benefit.

## Reproduce

From the application directory with the locked Python 3.12 environment and Git history, run

```sh
PYTHONHASHSEED=42 python -B -m evidence.30.plan_decode.compare > /tmp/plan-decode.json
python -m pytest -q evidence/30/plan_decode tests/unit/test_plan_record_readers.py tests/unit/test_plan_batches.py tests/integration/test_candidate_decode.py tests/integration/test_plan_wire.py tests/integration/test_validation_artifact.py tests/integration/test_publication_serializer.py tests/integration/test_publication_service.py
```

The driver verifies the previous decoder at revision `2cdd65a` by SHA-256. New module digests and machine details are recorded with the observations. Runtime varies with host load.
