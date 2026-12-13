# Preserving exact snapshot and projection bytes

On a four-aircraft synthetic cut, preparing 23,714 fixture rows used 82% less median CPU in the [first trial](results.json) and 71% less in the [repeat](repeat.json). Both trials recreated the same snapshot ID, projection manifest SHA and committed revision SHA. Each case compared the full returned bytes with its reference, including row contents and types.

| Operation | First control, ms CPU | First current | Repeat control | Repeat current |
|---|---:|---:|---:|---:|
| Build detached fixture rows | 1,256 | 231 | 729 | 209 |
| Hash typed rows | 618 | 500 | 539 | 409 |
| Hash fixture rows | 515 | 515 | 530 | 418 |
| Validate and encode a first insertion | 699 | 306 | 675 | 231 |
| Read and verify one committed revision | 589 | 402 | 780 | 443 |

Each figure is the median of four measurements, rounded to the nearest millisecond. The [harness](measure.py) alternates control and current order. It records elapsed and process CPU microseconds for each operation. Host load varied considerably. The first trial found no measurable improvement in the stored-row digest. These figures cannot establish end-to-end latency.

## What changed

* [Fixture storage](../../../focus/data/fixture_store.py) sends already validated plain JSON to the same canonical encoder without constructing another normalized object graph. A first nonempty transaction encodes one revision. Existing transactions still compare the exact encoded state before and after, so a boolean changing to an integer creates a revision. Strict decoding, revisions, SHA checks, scoped summaries, atomic head replacement and crash recovery remain in place.
* [Snapshot projections](../../../focus/data/projections.py) retain per-column SQL validation and a detached row per record. They convert the remaining dates, instants and UUIDs to their canonical JSON values directly. This replaces encoding and immediately parsing a JSON array for every row. The manifest still sorts by SQL primary key, rejects duplicate typed keys and hashes a newline-terminated array in column order. SQL readback uses the original independent encoding path. The acquisition path still verifies projections before commit and again before promotion.
* [Regression checks](../../../tests/unit/test_fixture_projection_fastpath.py) compare every snapshot column with the SQL wire, exercise missing nullable fields, equivalent UTC key collisions and detached copies, and reject invalid values and rehashed noncanonical revisions.

## Method and limits

Each run uses a new temporary fixture, [staggered source](../dynamic/source.py), 300 baseline and 200 rework tasks per aircraft. The application promotes one cut, reconstructs it from the sealed journal and verifies all projection tables before the paired measurements. The V1 snapshot occupies 26,790,997 bytes. The fixture revision occupies 22,468,606 bytes, including projections and the gzip transport. The 512 MiB limit remains on the raw snapshot.

The control preserves the original conversion and encoding algorithms and uses the same validators and SQL wire. The read comparison loads the same committed file under both encoders. The first-insert comparison covers state validation and encoding, excluding filesystem writes. Explicit garbage collection and output comparisons occur outside each interval. Both variants share the process, filesystem cache and synthetic cut. Peak RSS, including setup and comparison work, reached 247,864 KiB and 248,004 KiB in the two runs. The address-space limit was 850,000,000 bytes and the nice value was +15.

These are component timings. The benchmark does not run SQL Server, schedule the fleet, validate a plan, publish results or measure display readiness. The [dense trial](../dynamic/README.md) used a larger workload and is a separate measurement.

## Reproduce

From the application directory on Linux with the verification environment installed, run this command twice in fresh processes. The harness checks each comparison before printing the receipt.

```bash
PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 .venv/bin/python -B -m evidence.20.fixture_speed.measure
.venv/bin/python -m pytest -q tests/unit/test_fixture_projection_fastpath.py tests/integration/test_fixture_store.py tests/unit/test_snapshot_store.py tests/unit/test_snapshot_replay.py tests/unit/test_projections.py tests/unit/test_*projection.py
```
