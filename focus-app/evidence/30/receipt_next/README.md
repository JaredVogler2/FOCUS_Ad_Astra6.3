# Publication receipt verification

The stager reads FINAL and DETACHED for the same candidate. The signer independently decodes the stored artifact and checks FINAL, DETACHED and READBACK in that order. Previously each receipt caused a fresh traversal of all assignments, duties, job dispositions and commitments to hash the plan. Each group now computes the full and unsigned hashes together once. With both plan purposes, that saves six candidate traversals across these four groups.

Each worker privately owns its plan, decoded from immutable bytes under the closed candidate schema. It contains frozen records, tuples, frozensets, read-only mappings with private backing dictionaries and immutable scalar values. The receipt reader receives only a scope and a validation ID. Each receipt must pass before the next read. No hash is reused across a checkpoint, validation, worker boundary, retry or public single-receipt call. The independent validations, stager readback, signatures and published row checks are unchanged.

## Results

Two synthetic aircraft had 860 released jobs. The executable plan had 693 assignments and 1,057 duties. The forecast had 1,164 assignments and 1,734 duties. The driver selected the dense candidate format at this smaller size. It created both plans using a fixed search clock, zero improvement moves and no CP-SAT. Each candidate and all three artifact proofs passed with zero violations and zero required skips.

| Receipt group | Hash passes before / after | Median CPU before / after (ms) | Median elapsed before / after (ms) |
| --- | ---: | ---: | ---: |
| Executable stager | 2 / 1 | 271.794 / 125.793 | 318.727 / 154.865 |
| Executable signer | 3 / 1 | 195.370 / 60.141 | 199.804 / 60.630 |
| Forecast stager | 2 / 1 | 302.477 / 96.385 | 310.809 / 96.741 |
| Forecast signer | 3 / 1 | 471.415 / 125.688 | 490.675 / 181.501 |

The [paired measurements](results.json) cover in-memory receipt lookup and verification only. A warm-up preceded six measured pairs per group, alternating order. Each sample started with a freshly decoded publication. The workers shared a host, so timings varied. Peak RSS for the driver was 184,840 KiB under a 384 MiB address-space limit. SQL transport, scheduling, independent artifact validation, decoding, signing and dashboard publication are outside the timers. These measurements cannot establish a fleet deadline.

Both versions fetched the same scoped IDs in order, recomputed the same full and unsigned hashes and accepted the same proofs. Replacing each content hash in turn caused identical rejection codes and stopped reads at that receipt. The [tests](../../../tests/unit/test_publication_receipt_group.py) also cover missing proofs, skipped checks, wrong kinds, storage errors, swapped stages, nested mutation attempts, fresh hashes after retries and public verification.

## Reproduce

Run from `focus-app` with the verification dependencies and Git history. The [driver](compare.py) checks both control file hashes against the recorded revision. The recorded application came from a source archive with the two revised modules overlaid, so Git commit and dirty status are null. The base revision, module hashes and complete Python source fingerprint identify the tested code.

```bash
set -eo pipefail
archive="$(mktemp -d)"
git archive 75c69905e493f8f57f6a60a62092d65e063b01d5 \
  focus tests fixtures schema sql queries requirements.lock tools pyproject.toml | tar -xf - -C "$archive"
cp --parents focus/publication/service.py focus/validation/publication.py \
  tests/unit/test_publication_receipt_group.py evidence/30/receipt_next/compare.py "$archive"
PYTHONHASHSEED=42 PYTHONPATH="$archive" .venv/bin/python -B \
  "$archive/evidence/30/receipt_next/compare.py" > "$archive/results.json"
.venv/bin/python -m pytest -q tests/unit/test_publication_receipt_group.py \
  tests/integration/test_publication_service.py tests/integration/test_validation_artifact.py \
  tests/integration/test_plan_wire.py tests/integration/test_publication_serializer.py
```
