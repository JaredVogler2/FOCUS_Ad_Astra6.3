# Reusing values while loading typed snapshot rows

The [50-aircraft staging diagnostic](../staging50/README.md) spent much of its time converting decoded rows to the immutable records used by the independent validator. The [first comparison](../snapshot50/typed30paths.json) timed the conversion step after a separate walk to share repeated strings. This [paired comparison](results.json) includes that walk in the control, the equivalent value reuse in the revised reader, and collection of the typed rows in both versions.

In 20 alternating pairs, the median CPU time for all seven batches fell from **56.948 to 44.685 ms**, a **21.53% reduction**. The revised reader used less CPU in 19 pairs. Median reader setup, paid once per snapshot, increased from 0.741 to 1.142 ms. Peak process RSS was 79,416 KiB. These are samples of 256 synthetic rows per collection with equal weight per collection. Individual collection medians do not sum to the median total.

| Collection | Control median ms | Revised median ms |
| --- | ---: | ---: |
| Census jobs | 2.273 | 1.648 |
| Duration estimates | 8.609 | 7.773 |
| Graph edges | 8.006 | 6.994 |
| Pool members | 3.989 | 2.246 |
| Job requirements | 14.185 | 10.260 |
| Inspection triggers | 7.837 | 5.643 |
| Quality phases | 11.607 | 9.401 |

The reader shares exact strings during field conversion. It reuses immutable regular windows and inspection counts after full field validation, before calling the record constructor. Individual worker facts, job identities and evidence remain distinct. Every record still passes its constructors and domain invariants. [Tests](../../../tests/unit/test_hydration_pooling.py) check wire equality and malformed values, including booleans in integer fields and a change to one record's evidence.

## Reproduce

Use the synthetic [sizing frames](../snapshot50/README.md#reproduce) and the `focus-app` directory from a separate checkout at `aa2143e`. The script verifies the SHA-256 of both control modules before loading them. All other imports, including the canonical codec and the domain constructors, are shared. Run from the application directory with the virtual environment active.

To match the source hashes in the recorded result, prepare a disposable copy of the application at `aa2143e`. Copy this revision's `focus/data/staging_snapshot.py`, `focus/data/typed_batches.py`, `evidence/30/hydration/` and `tests/unit/test_hydration_pooling.py` into it. The recorded measurement preceded the separate change to `focus/codec.py` for chunked record hashing. Keep the control checkout unchanged.

```bash
(ulimit -v 690000 && PYTHONPATH=. PYTHONHASHSEED=42 nice -n 12 python -B \
  evidence/30/hydration/compare.py /tmp/measure30/50 /path/to/aa2143e/focus-app)
python -m pytest -q tests/unit/test_hydration_pooling.py tests/unit/test_typed_batches.py \
  tests/unit/test_stager_batches.py tests/integration/test_dense_staging.py
```

The [script](compare.py) checks the input hashes against the prior sampling run, then alternates the first reader after one warm-up. Each pass uses freshly decoded JSON, empty pools and new readers. Each version must reproduce the original canonical bytes and equal the independent generic conversion. The result includes separate reader setup times. Input extraction, frame checks, JSON parsing, setup, final lookup construction, SQL, plan validation and publication are outside the timed region. The samples establish no full-cycle or live timing result.
