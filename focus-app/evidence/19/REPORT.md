# Stage 19 · Publishing the shift plan and checking work before dispatch

**Synthetic development evidence · 13 December 2026**

The [50-aircraft trial](fleet/README.md) published a first executable plan in 93.702 seconds including an independent check of the stored rows, signatures and frozen goals. The next cut used that signed plan as its incumbent. The repaired executable took 79.702 seconds through the same checks. Including its forecast took 167.047 seconds from the start of that second trial. The two sampled dispatch checks per shift were timed separately.

**The trial covered 800 jobs.** The normal-relief fixture uses 12 baseline and 4 rework jobs per aircraft. The estimates exclude a trusted display and a live pull. The 900-second deadline for the full workload remains unproven. The customer's upper estimate is 4,500 baseline and 3,000 rework jobs per aircraft.

## What crews could use

The [file replay](cli.json) used six synthetic aircraft with 19 jobs. The fixture producers certified their coverage through the cut for this example. The executable publication had 25 assignment segments, 38 crew entries, 42 duties, three frozen team-shift goals and 21 earning units. The earliest assignment passed the separate current-facts check. The forecast had 32 segments and no goals. One delivery projection remained unknown. Each plan has an independent ID, content hash, three validation receipts and a signed display manifest. Repeated commands returned the original IDs. Only the signer could rebuild the display.

In the larger trial all 50 aircraft had known projected finishes. Forty rates came from exact pairs and ten from the same minor model across customers. The [independent replay](fleet/verify.py) checks exact rational penalties, the site-local calendar boundary, identifiers, signed manifest equality, zero crew overlaps and zero cross-aircraft precedence links. The second executable reconciled 1,416 prior segments. The 1,116 outside the three-day commitment window remain accounted for. The 300 in the window split into 230 kept, 14 completed, eight with an alternate crew on time and 48 merged. See the [shift records](fleet/shifts.jsonl) for classifications and cost components.

## Acceptance checks

| Case | Expected | Observed |
| --- | --- | --- |
| A48 | Refuse changed plan and stage bytes before signing. | [Six alterations](../../tests/integration/test_publication_serializer.py) covering crew, injected rework root, time zone, station and load, offset and source hash failed both checks. [Sixteen SQL-backed copies](replica.json) with a foreign prior, missing commitment, changed offset or incorrect outcome also failed. |
| A51 | Recover once after any interruption and preserve the prior head until finalization. | [Eight crash points](recovery.json) returned the same second plan. Earlier goals stayed identical. Separate tests rolled back an uncommitted projection and raced two writers. The loser saw PLAN_HEAD_MOVED. |
| A52 | Reject unauthorized, skipped, altered or replayed evidence. | [Worker checks](../../tests/integration/test_publication_service.py) rejected wrong roles, missing approval, wrong scope, reused stage keys, skipped coverage, virtual execution and invalid signatures. Modified accepted signatures and corrupted stages could not dispatch. |
| A53 | Recheck current facts, retaining the accepted history. | [Revocation replay](dispatch/README.md) allowed the initial action, then blocked that assignment and stored a repair request. A later cut also caught withdrawn attendance, an unfinished predecessor, shortage and calendar and duty changes. The before and after publication hashes match. |
| A87 | Serve current routes without decoding plans or snapshots. | [177 requests across 14 routes](web/README.md) invoked no plan or snapshot decoder, signer or key lookup. Stored rows matched the accepted digest and signer verification rejected a changed digest. Readiness stays unavailable to the web role pending trusted verification. |
| A98 | Deny publication to application and web principals. | [SQL role tests](../../tests/integration/test_publication_sql.py) denied staging, acceptance and finalization to the pipeline worker, reader and command roles. The stager could not read raw source datasets. |
| A128 | Freeze effort and tiers once from the signed executable. | [Goal checks](../../tests/integration/test_publication_goals.py) exercised commitments, all four edge types, shift slip, lookahead, missing evidence, exact split effort and overnight work. Replans and cancellations did not lower earlier baselines. |
| A143 | Sign and project using only the checked document, authorization and acceptance instant. | The fixture signer made zero snapshot payload reads. SQL denied that column to the signer, and both plans finalized twice with four total history entries. Recomputed goals and manifests agreed. |

## Worker boundaries

1. The [app worker](../../focus/publication/service.py) loads an admitted cut and completed scheduling worker receipt. It checks FINAL, freezes [tier inputs](../../focus/valuation/priority.py) in a [canonical document](../../focus/publication/serializer.py) and binds both FINAL and DETACHED to the exact outgoing bytes.
2. The stager checks those receipts, stages privately, reads back the bytes and [hydrates the sealed input](../../focus/data/staging_snapshot.py) without source table privileges. It runs the independent READBACK checks. A completed retry must match the original proof and bytes.
3. The signer confirms role and approval, verifies every byte binding, signs and checks a domain-separated HMAC, and [accepts](../../focus/data/plan_store.py) with [frozen goals](../../focus/publication/goals.py). The synthetic CLI uses an explicit fixture approver and a private local test key. Automatic acceptance stays off. The web app has no signing key.
4. The signer writes all six [normalized row groups](../../focus/publication/projections.py) and signed counts in one transaction. The read-model and manifest crash tests observe that same commit. A [separate row digest](../../focus/data/publication_projections.py) must match before finalization appends head history and moves the head by expected version. The forecast records delivery observations only after finalization. Replaying an older publication cannot revive it.
5. The [dispatch worker](../../focus/publication/dispatch.py) and lead ranking share the action decision. Dispatch also checks independent evidence and stores the result separately from the frozen plan. [Batch comparisons](dispatch/batch.json) reproduced single-check receipts exactly.

The [changed-path inventory](../../docs/execution/STATUS.json) includes SQL migration 7, regenerated tables and grants, independent validator bindings and CLI endpoints. Migration 7 supports the longest recognition gate basis. It preserved all earlier migration hashes. The seventh application migration and the snapshot admission revision 10 are distinct versions.

## Capacity and remaining risks

- The [stager experiment](staging/README.md) found that reading one 7,500-job input took over 32 seconds. Its independent FINAL checks took under two seconds after reconstruction. The fixture now serves unverified status from one atomic pointer of at most 4 KiB and [reuses verified history](../../tests/integration/test_delivery_fixture_history.py) during delivery recording. Neither change makes the full publication worker constant-memory.
- [Manifest hashing](manifest/README.md) streamed 375,000 blocked dispositions and 50 unknown outcomes. The [tier experiment](tiers/README.md) limited the time window indexed for downstream work. Both are component tests. They do not demonstrate a feasible fleet solve.
- [Packing experiments](manifest/CAPACITY.md) round-tripped a forecast from 36.63 MB to 7.72 MB and a snapshot from 114.24 MB to 23.99 MB. At 50 times that density even the packed snapshot exceeds the current raw limit. The experimental encoding remains outside the application. Keep evidence, monetary precision, line keys and unknowns intact.
- [Dashboard prototype](../../docs/execution/dashboard/README.md) and [query lab](../../docs/execution/dashboard/ranges/README.md) are independent designs. The web shell has not received a trusted display verification result. The operational display, evaluation, identities, real source authority, custody, permissions and runner timing require further verification. The present CLI is limited to local fixture handoffs. A production pipeline must never copy a test key or depend on a local runtime directory.
- Stage 20 must orchestrate failed executable attempts explicitly. The standalone Stage 19 success path requires the executable for the same snapshot before forecasting. The later pipeline must also allow a conditional forecast after a terminal executable failure without making that forecast executable. Protect the shift's plan of record by finalize time.

## Reproduce

From `focus-app`, with the documented Python environment activated, use isolated synthetic storage. The SQL harness creates a disposable SQL Server 2022. Do not aim it at a company instance.

```bash
python -m pytest -q tests/integration/test_publication_*.py tests/integration/test_dispatch_*.py --tb=short
python -m evidence.19.replay cli
python -m evidence.19.replay recovery
python -m tests.integration.test_publication_web
python -m tests.integration.test_dispatch_accepted
python -m evidence.19.fleet.verify
python tools/check_imports.py
python tools/schema_tool.py generate --check --strict
bash tools/rehearse_sql.sh 1 > /tmp/sql-19.json
python -m evidence.04.rehearse --aircraft 1 > /tmp/offline-19.json
python -m evidence.04.compare_rehearsals /tmp/offline-19.json /tmp/sql-19.json
```

The CLI replay launches separate processes for `prepare-publication`, `publish --until readback`, `publish --until accepted --mode fixture`, `project` and `dispatch-check --plan … --assignment …`. Compare IDs and signatures within one run. New worker IDs, timing and random test keys can change hashes between independent trials. The [SQL rehearsal](sql-1.json) matched all [56,021 rows across seven tables](parity.json) from the file replay. The stable schema run passed 23 delivery tests, 149 SQL storage checks and 84 selected source and scheduling checks. A separate run exercised the final concurrent writer test. These suites overlap.

The final Stage 19 gate passed 158 tests with one SQL-only skip. Its SQL cases ran separately with the real grants. The additional SQL run passed seven tests including the race between concurrent writers. The full regression attempt during development passed 2,918 tests with 33 skips and eight failures from an old in-memory fixture reader seeing the new pointer format written by a subprocess. No published data was changed. A fresh process on consistent code passed all 20 repair cases, including all eight failures. The separate projection file passed 22 tests. Use one revision of the application across fixture processes.
