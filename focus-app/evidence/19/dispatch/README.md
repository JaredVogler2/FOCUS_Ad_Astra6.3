# Dispatch rechecks on synthetic data

Run from `focus-app` with the project environment activated.

```sh
python -m tests.integration.test_dispatch_accepted
python -m pytest -s -q tests/integration/test_dispatch_batch.py
python -m pytest -q tests/integration/test_dispatch_*.py tests/integration/test_validation_dispatch.py
```

The first command produces the evidence in [adverse.json](adverse.json). Each run uses an isolated fixture journal and a temporary signing key. Identifiers and hashes may change between runs. Compare the before and after hashes **within** a run. They include the accepted publication, signed stage, projection, goals, head history and prior validation receipts. New DISPATCH receipts are excluded from the comparison.

At 10:00 UTC the first assignment was allowed. A second source cut included a certification revocation. At 10:02 the same assignment was blocked and a repair request was recorded. A third cut added attendance withdrawal, a reopened shortage, changed work and station dates and a conflicting duty. At 10:05 the dependent assignment also lacked an observed predecessor release. Both blocked results were read back with their repair requests. The independent validator checked all required dispatch groups in each case.

[batch.json](batch.json) reports the second command's `S19_DISPATCH_BATCH` comparison. It samples assignments across shifts in a nine-aircraft fixture. Both paths receive the same pre-built validation input. Each result must have byte-identical canonical receipts for the single-action and batch paths, including every denial. These are validation-only measurements. They exclude acquisition, scheduling, publication, persistence and display. The 50 in this file counts assignments.
