# A87 · Stage 19 web access

[The recorded trial](a87.json) made **177 requests across all 14 current Flask routes**. It used 11 fixture personas plus an anonymous session and exercised both dashboard layouts. All authenticated dashboard pages returned 200. Both anonymous dashboard requests redirected to sign-in. Only three authorized identities could read the completed worker receipt. The other signed-in identities received 404 and the anonymous client received 401. MCP used the same permissions. The completed run rejected cancellation.

The [test](../../../tests/integration/test_publication_web.py) first acquires synthetic data and runs the worker, stage readback, acceptance and finalization. Before starting the web application it recomputes the six persisted display groups' manifest, compares it to the accepted plan and verifies its signature with the fixture signer. A changed manifest digest fails verification. The signing key stays out of the web settings.

Python function entry counters then cover web startup and the full HTTP exercise, including function aliases. There were **zero calls** to plan and snapshot loaders, decoders, decompression paths, signing or key retrieval. Positive controls counted 36 reads of the bounded two-plan header and 36 source head reads. No full plan-head lookup ran. The generic JSON integrity check ran six times on worker requests and six on receipts, once per authorized REST or MCP read. The test verifies the caller and exact worker hashes separately from artifact access.

## Limits

- The web role can see the accepted head but lacks a trusted display verification result. It still reports `manifest_ok=false` and `/health/ready` returns 503. Authenticated context reports the plan ID with the executable display disabled. This test covers the current shell and API. It leaves verified plan display and the expanded role dashboard registry for a later stage.
- The local fixture serves both plan summaries from the same atomic journal pointer, bounded at 4 KiB. The link to the committed version is checked for damage. A missing, stale or invalid summary cannot establish trust. Serving the pointer does not authenticate the full journal. Workers validate the underlying contents. The count excludes database queries and full dashboard rendering.
- This trial runs against temporary synthetic records. Worker and plan IDs, key IDs and digests can change between runs. The checks compare rows and signatures from the same run. The evidence contains no secret, session token or payload.

## Reproduce

Run from `focus-app` using Python 3.12 or newer.

```sh
.venv/bin/python -m pytest -q tests/integration/test_publication_web.py
.venv/bin/python -m tests.integration.test_publication_web
```
