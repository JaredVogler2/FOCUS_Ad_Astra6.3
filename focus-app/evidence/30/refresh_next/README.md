# Keeping a local master order history

For a previously initialized SQLite history, a verified update took **1.164 s** at the median. Importing the next full cut into a new database took **17.633 s**. Both produced the same 213,897 current orders. This isolates one synthetic input on local disk. It excludes source queries, network transfer, other feeds, staging, scheduling and publication.

## Workload and measurements

The [mixed-order fixture](../delta_next/mixed.py) releases work on 50 aircraft. From October 26 to October 27, 2026 at 09:40 UTC, 204,675 prior orders gained 9,225 releases, 500 status updates and three deletions. The producer sends one net operation per changed line and order. The change file contained 5,127,079 bytes, **94.66% smaller** than the 95,982,576-byte next full file. The prior file contained 91,806,720 bytes. These are uncompressed JSON Lines sizes.

| Local operation | Median wall seconds | Range in three trials |
|---|---:|---:|
| Initial import of the prior cut | 19.377 | 10.224–22.961 |
| Apply changes and verify the new cut | 1.164 | 1.157–2.554 |
| Reimport the entire new cut | 17.633 | 13.540–24.001 |
| Export after changes | 1.128 | 0.630–1.165 |
| Export after reimport | 1.136 | 0.798–1.567 |
| Reconcile current history separately | 0.499 | 0.314–0.680 |
| Export the prior cut from history | 1.436 | 0.949–1.917 |

The apply step checks the change stream and **scans all active payloads** to verify the resulting count and SHA-256 before commit. It parses and mutates the 9,728 changed orders. The separate reconciliation above repeats the scan for comparison. If the next consumer needs a complete file, the median paired times including export were **2.292 s** after applying changes and **19.200 s** after reimport. Each export was hashed again from disk outside the timed operation.

Independent confirmation still costs time. Generating the complete expected census and SHA-256 once from the synthetic source took **8.007 s**, measured separately. Adding that to the median apply gives **9.171 s** before export, source-side change extraction or transfer. The producer must supply independently trusted, complete evidence for each cut. The fixture also took 11.725 s to build the prior and change files together and 9.896 s to generate the separate full-import file. These steps use the same synthetic edit rules. Neither full census uses the change stream or reads SQLite.

The two-cut database retained 214,400 versions, including the previous values of 500 updated and three deleted orders. Its file grew from 132,411,392 to 139,051,008 bytes. The single-cut reimport used 138,395,648 bytes. These figures exclude transient journals and exports. Peak process RSS was 86 MiB, including fixture generation. The [receipt](results.json) records all timings and SHA-256 values. Every prior export matched the original file’s SHA-256. Both next-cut exports matched the [independent expected hash](../delta_next/mixed.json) in every trial. This is a local history experiment with no scheduling or stage approval authority.

## Reproduce

Run from `focus-app` with the project environment active. The recorded run used Python 3.12.14, SQLite 3.53.1, one CPU on a shared Linux host and a 1,400,000 KiB virtual memory limit. Each trial used new local databases and reused the same input files. Trial two reversed the refresh order. The benchmark did not flush OS caches between trials. Choose an allowed CPU in place of 2 when necessary.

```sh
python -B -m pytest -q -p no:cacheprovider evidence/30/refresh_next
(ulimit -v 1400000 && taskset -c 2 python -B -m evidence.30.refresh_next.measure) > /tmp/orders-refresh.json
```

The tests verify the archived receipt and execute both paths for one aircraft. The full benchmark creates temporary files and retains only its JSON output.
