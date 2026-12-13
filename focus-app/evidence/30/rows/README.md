# Source row memory

On the [50-aircraft test host](../production/50/python.failure.json) the [comparison](compare.py) generated 20,000 synthetic 17-column master rows in reverse order, with either 20,000 unique keys or four rows per key. A new Python 3.12.14 process captured, compressed, decoded and checked the records for each sample. Use a separate checkout of `c4c8b75` for the previous implementation. Run from the application directory once with each checkout as the only project root on `PYTHONPATH`.

```bash
PYTHONPATH=. python -B evidence/30/rows/compare.py --unique
PYTHONPATH=. python -B evidence/30/rows/compare.py --duplicates
```

| Input | Previous peak KiB | Compact peak KiB |
| --- | ---: | ---: |
| [Unique](unique-before.json) | 83,932 | [65,256](unique-after.json) |
| [Tied](duplicates-before.json) | 82,620 | [65,004](duplicates-after.json) |

Both raw and compressed SHA-256 values match within each pair. Container size per row (excluding values and shared index) fell from 504 to 224 bytes. Character values retain their full length. These single samples measure the source adapter. The graph, projection storage and solver have additional memory costs.
