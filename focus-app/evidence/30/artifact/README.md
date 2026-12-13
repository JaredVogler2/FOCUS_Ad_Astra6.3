# Candidate and publication memory on one aircraft

The largest measured part of the executable V1 publication was the dependency evidence. The hard edges and rework links alone occupied **23,740,281 of 31,978,889 bytes**. That is 74.24% of the canonical document. The [executable receipt](results.json) also shows a much smaller memory improvement available from the job disposition representation.

## Scope

Both experiments use the clean synthetic generator at commit `d77b36bbfd6d2e6f8ece6a2d2bfb76e4ecf9b6b1`, seed 2601027, one aircraft, 4,500 baseline tasks and 3,000 rework tasks. The original 7,500 jobs include 5,400 open tasks. Each run creates a fresh source cut, admits and verifies it, and uses one neutral priority order. The optimizer's own PATH and FINAL checks run against the admitted cut. The diagnostic constructs a single-path receipt labeled `PROFILE_SINGLE_NEUTRAL`; that label cannot pass the repository's stop-reason allowlist. The writer calculates the canonical unsigned candidate and prepares a V1 publication document. A separate process runs the publication reader, six display projections, typed column preparation and manifest hashing. No payload or journal is checked in.

This omits economic redispatch, full search, an accepted incumbent, database candidate or stage persistence, independent publication checks, signing, head movement and web display. No production data or live systems were used. Times and process peaks are local diagnostics. Neither the 50-aircraft memory target nor the shift deadline is proven by this experiment.

## Measured executable

The neutral path placed 974 jobs, blocked 4,426 and retained 2,100 verified complete. The 9,662 deferred phase references are included. PATH covered 14 groups and FINAL covered 15, both with zero violations and zero required skips. Twelve goals were drafted.

| V1 section | Rows | Canonical field value, bytes | Approximate retained bytes in reader |
| --- | ---: | ---: | ---: |
| Hard edges | 23,846 | 19,435,700 | 42,643,525 |
| Rework links | 3,000 | 4,304,581 | 9,263,025 |
| Embedded candidate | 1 | 6,394,485 | 11,969,956 |
| Labels | | 1,223,407 | 4,167,507 |
| Incumbent declaration | 1 | 360,421 | 825,089 |
| Goal drafts | 12 | 255,418 | 825,928 |
| Entire publication | 1 | 31,978,889 | 69,710,574 |

| Candidate detail | Rows | Canonical field value, bytes | Approximate retained bytes in reader |
| --- | ---: | ---: | ---: |
| Job dispositions | 7,500 | 4,022,555 | 7,571,757 |
| Assignment segments | 1,345 | 1,592,583 | 2,926,075 |
| Duties | 2,372 | 772,933 | 1,445,708 |

The unsigned candidate measured 6,394,336 bytes, or 1,455,566 with SQL transport gzip. The full V1 publication measured 5,985,873 bytes with transport gzip. Both application limits apply **before** transport gzip. The writer reached 690.05 MiB peak RSS by verified replay and did not exceed that high-water mark during the rest of this single decode. The fresh reader peaked at 157.68 MiB during `strict_loads`. The display row dictionaries and the store-ready dictionaries added approximately 5.82 MB and 5.16 MB, respectively, to the typed document.

The writer recorded equal contents but distinct row objects for all 1,345 assignments, 2,372 duties and 7,500 dispositions across the retained PATH and FINAL candidate. `MaxRun.retained` keeps each improving PATH until persistence. `engine/projections.py` builds new dictionaries for every job. During `CandidatePlan` normalization, opaque objects pass through `codec._untyped` and `_mapping`, which copy the mappings before wrapping them with `MappingProxyType`. The plain dictionaries can coexist with those new copies. Typed assignments and duties are already frozen, slotted records. Their shallow sizes measured 128 and 112 bytes. On the reader side the JSON decode recreated 2,372 person key objects for only 97 distinct values, and 1,345 pool key objects for 50 distinct values.

In the isolated reader, an immutable slotted mapping with five fields reduced the disposition row container from 224 to 72 bytes. All 7,500 rows compared equal and the canonical array SHA-256 matched. The standalone array fell from 7,571,813 to 6,431,813 estimated bytes. This saves 1,140,000 bytes on one candidate, with the nested deferred evidence preserved. The experiment never substitutes the prototype in a production plan. A future optimization must restrict the fast path to an exact validated immutable type, validate all nested tuples and retain current checks for mutable input, invalid keys and floats. The 152-byte row saving would be about 54.36 MiB per candidate for 375,000 dispositions. It does not reduce the encoded document size.

The retained sizes use identity-deduplicated `sys.getsizeof` traversals of the relevant values, including the dictionary behind a mapping proxy. Shared references count toward the first field visited within each traversal. Whole-array and per-field estimates can therefore differ slightly. They exclude interpreter and allocator overhead and are separate from sampled Linux process memory. The sizing traversal itself retains visited IDs, so the reader high-water mark after the `estimate` stage includes diagnostic overhead. Wall and CPU timestamps are cumulative within each child.


## Limits at the pinned commit

Paths and line numbers here refer to `d77b36b`.

| Boundary | Check |
| --- | --- |
| Candidate creation | `focus/engine/schedule_cli.py:145–153` buffers the unsigned canonical candidate in a `BytesIO` before the storage check. The writer must be bounded during encoding, including diagnostics and retry paths. |
| Candidate storage | `focus/data/plan_store.py:286–291,405–435` sets the default 512 MiB limit and checks the uncompressed payload on both backends. Lines 383, 436–469 bound fixture and SQL decompression and verify the scoped digest. |
| Candidate reader | `focus/validation/decode.py:23,324–338` rejects oversized raw input. Lines 313–321 compare the normalized encoding in place. The nested publication path decodes a candidate object from an already parsed envelope. |
| Publication creation | `focus/publication/serializer.py:107–120` caps the streamed document at 512 MiB. `focus/publication/service.py:212` applies the repository limit before FINAL and DETACHED publication checks. |
| Stage handoff and storage | `focus/pipeline_publication.py:69` passes the limit to `focus/publication/commands.py:73` for fixture handoff. `focus/data/plan_store.py:637` checks the raw document length before staging. Lines 701–717 check decompression on stage readback. |
| Stage reader and signer | `focus/validation/publication.py:43,83–86` bounds artifact input before JSON decode. `focus/data/publication_store.py:92` applies the same limit to signer reads. `focus/data/payloads.py:115–136` rejects malformed, concatenated or over-expanded gzip and verifies the SHA. |
| SQL transport | `sql/migrations/0001_baseline.sql:3139,3279,6873–6905` uses `varbinary(max)` for compressed payloads. The stage procedure checks SHA-256 after decompression. There is no additional 512 MiB check in this DDL. |

The capacity target is 536,870,912 bytes per stored canonical document. Gzip only changes transport size. The one-aircraft writer temporarily retains the snapshot and the validated plan while preparing the document. The reader calls `strict_loads` on the whole publication. This creates a UTF-8 text copy during parsing, followed by untyped containers and subsequently typed rows. The display path materializes all six row groups and then constructs and sorts another set of typed rows in `focus/data/plan_store.py:_rows`. Compressed size is therefore a poor predictor of peak RAM.


## Measured forecast and representation trials

The [forecast receipt](forecast.json) uses the same verified snapshot ID as the executable. Its 5,400 open jobs were all conditional. It retained the other 2,100 verified complete jobs and produced 7,232 assignments and 10,166 duties. PATH and FINAL again covered 14 and 15 groups, respectively, with zero required skips or violations. The new writer's RSS peaked at 690.66 MiB by verified replay. The unmodified V1 reader's peak through preparation was 209.37 MiB. A third process measured two isolated representations with a peak RSS of 363.51 MiB, including the original document, expansion comparisons and diagnostic overhead.

The V2 size experiment starts from the verified V1 reader's document. It sets `publication_version=2` and replaces only the two graph collections with `{"count": len(rows), "sha256": wire_sha(rows)}` each. It confirms that restoring the collections and version reproduces the original V1 digest. The [script](profile.py) separately applies the existing `focus-digest-3` frame encoder to the full unsigned candidate and to this smaller publication. Both experiments compare every reconstructed byte with the original logical JSON and exhaust the decoder. For the unsigned candidate it also requires the original typed candidate and ID on normal V1 decode. Each experiment used one frame. This is a sizing experiment. It does not install a new candidate format, validate a V2 transfer against a second source, or claim successful persistence.

| FORECAST representation | Measured bytes before transport | With gzip, bytes | Hypothetical ×50 before transport, MiB |
| --- | ---: | ---: | ---: |
| V1 unsigned candidate | 13,925,192 | 2,742,441 | 664.00 |
| Framed unsigned candidate | 2,166,307 | 1,662,924 | 103.30 |
| V1 publication | 41,641,544 | 7,821,288 | 1,985.62 |
| V2 with graph counts and hashes | 17,901,444 | 3,806,326 | 853.61 |
| Framed V2 | 2,720,779 | 2,088,079 | 129.74 |

Encoding the forecast candidate took 1.552 CPU seconds, expansion and comparison 0.722. For the V2 document these costs were 2.062 and 0.809 CPU seconds. All timings are individual observations. The two framed representations in the table are separate experiments. The V2 publication embeds the full logical plan once.

## Implications for 375,000 tasks

The ×50 column is simple arithmetic applied to one observed aircraft. It is **not a 50-aircraft result**. The fraction of blocked jobs, travel, staffing, contingencies, splits, open repair commitments, deferred evidence, dictionary reuse and crossing frame boundaries all affect the size. The [earlier five-aircraft study](../production/5/python.json) had 12,433 executable and 32,095 forecast assignments. The executable average of about 2,487 assignments per aircraft is substantially above the 1,345 measured here. Multiplying the executable V1 graph collections alone by 50 gives 1,132.02 MiB. The corresponding figure for the unsigned executable candidate alone is 304.91 MiB. The larger forecast demonstrates why both independently persisted objects need testing against the 512 MiB limit. A smaller file alone cannot establish a peak under 8 GiB.

## Recommended implementation sequence

1. **Reduce publication graph expansion.** Bind the count and ordered canonical digest of each graph collection to the signed plan and its immutable source. The app and independent stager must each rederive both references from verified snapshot rows, including blocked jobs, and reject substitutions even with a recomputed outer hash. Validate the exact field types and retain the V1 read path.
2. **Define a separate, deterministic candidate wire version.** Preserve `CND-<sha256(unsigned canonical payload)>`, `ContentSha` and `ValidationReceipt.plan_sha` as the same identity. For new high-volume cuts, declare the encoding in the candidate's hashed receipt before computing its ID. Old receipts without the declaration must keep their previous IDs. A new wire format needs an explicit discriminator distinguishing candidate, publication and snapshot data, fixed canonical framing, and deterministic selection for all PATH and FINAL records. Do not silently wrap the old bytes while passing their digest as the digest of the new document. If compressed frame bytes contribute to identity, prove identical output across supported runtimes or pin the codec revision. The prototype checks equality of decompressed logical data only.
3. **Keep the integrity checks aligned.** Coordinate `engine/projections.project_candidate`, `contracts/planning.CandidatePlan.__post_init__` and root-record `codec.content_sha256` for the unsigned hash. Independently recompute that hash and the full logical candidate hash in `validation/plan._hashes`. The latter already serves `validation/publication.publication_capability` and `validation/dispatch`. Preserve the checks in `engine/schedule_cli.persist` and the repository's scope, parent and exact-replay checks. `Plans._put` derives the primary key from the stored payload. `Plans._read` and `record_validation` require the digest to match the candidate ID suffix. Neither back end needs an alternate ID lookup if those invariants hold.
4. **Bound the reader by frame and row.** Reuse the exact dictionary and expansion safeguards of the snapshot codec in a shared transport layer. Enforce limits on wire length, logical expansion, frame count, frame size, record size and array cardinality. Feed verified rows into the existing closed typed schemas in `validation/decode.py` and compare canonical bytes before release. Reject alternative spellings, duplicated or missing fields, altered receipts, stale IDs, corrupt final frames or trailing bytes. Ensure both standalone `decode_candidate` and nested `decode_candidate_object` rebuild the same identity. `validation/stored.validate_stored` must still bind the candidate to the independent scoped snapshot. Avoid re-encoding an entire compressed payload for each repeated check by measuring and bounding the number of passes. Never trust a digest supplied by the object being checked.
5. **Measure retained data separately from encoded data.** Reuse immutable equal activity rows for PATH and FINAL of the same verified winner. Investigate bounded per-decode reuse of exact typed person, pool and timestamp values. Limit retained search alternatives by spooling canonical bytes with independent lineage checks and preserve every required audit receipt. Stream typed projection batches in primary-key order with duplicate checks and exact manifest reconstruction. The prototype materializes small inputs for comparison and is unsuitable as the large-reader implementation.
6. **Demonstrate both purposes at scale.** Test V1 compatibility, deliberately malformed frames, changed decision or crew, wrong scope, missing last row, collision, app/stager/signer isolation, retry equality and old-head recovery. Run the cold and repeated 50-aircraft measurement including acquisition, two-purpose optimization, independent validation, readback, authorized display, deadlines and separate process peaks before making capacity claims.

## Reproduction

Use Linux, the development Python environment with assertions enabled, and a clean pinned worktree. The script caps each sequential child at 1 GiB virtual memory. It writes only temporary synthetic data and prints aggregate JSON. From `focus-app` run the following commands.

```sh
work=$(mktemp -d)
git worktree add --detach "$work/pinned" d77b36bbfd6d2e6f8ece6a2d2bfb76e4ecf9b6b1
.venv/bin/python -B evidence/30/artifact/profile.py "$work/pinned/focus-app" > "$work/results.json"
.venv/bin/python -B evidence/30/artifact/profile.py "$work/pinned/focus-app" FORECAST > "$work/forecast.json"
git worktree remove "$work/pinned"
```

Compare the snapshot ID, decision digest, row counts, validation coverage and byte-equality checks. Measured durations enter the diagnostic receipt, so reruns can change candidate hashes, publication hashes and compressed byte lengths. The complete logical facts and exact readback must agree within each run.
