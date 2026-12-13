# Candidate-start sweep trial

The [Rust function](../../../native/src/sweep.rs) accepts a single-role request and precomputed qualification intervals and free start ranges for each eligible person. It counts a person at most once, checks activation headroom, excludes protected breaks and returns half-open start ranges. Whole credentials must individually cover the work interval. The function also reports whether the headcount conditions passed before removing breaks, preserving Python's cache behavior.

The [test adapter](../../../tests/native/test_sweep.py) uses protocol 3 and falls back to Python on unsupported inputs. Bounds limit each call to 4,096 start minutes, 1,024 people, 256 intervals per sequence and 32,768 interval pair checks. Production dispatch stays in Python.

## Differential checks

[Four reproducible traces](sweep.json) of 450 operations each matched exhaustive Python after every operation. They compared exact outcomes and reasons, reservations, duty, pool activation and charged minutes. The 469 search operations included 157 successes. There were 270 Rust sweeps, 53 Python pool-cap rejections before the sweep and zero unsupported-input fallbacks. Search can exit before the sweep when limits such as the latest finish preclude a placement. Insert, remove, swap, crew choice, travel, final fit and booking remained Python code.

The tests also checked 1,000 random interval cases against an independent minute grid, 512 synthetic requests against Python's start sequence, and boundary cases including unsupported shapes and arithmetic limits. A separate test forced one oversized interval sequence and one unsupported role request, and verified both fallback counts and results.

## Isolated timings

Median CPU milliseconds over seven alternating pairs, each processing 256 synthetic requests with 24 people and 451 possible minutes. The trial includes Python packing, the Rust call and start iteration. Both sides used precomputed interval lookups. All output sequences agreed.

| Consumer and inputs | Python | Trial |
| --- | ---: | ---: |
| First start, open intervals | 8.966 | 5.513 |
| All starts, open intervals | 17.503 | 7.878 |
| First start, fragmented intervals | 30.745 | 7.164 |
| All starts, fragmented intervals | 54.953 | 11.978 |

The [record](sweep.json) includes source and module hashes, hardware, seed, policy, elapsed samples and the Git base. These timings exclude real eligibility and free-range calculation, final crew selection, solver and publication. A fleet-scale scheduling benefit remains unproven.

From `focus-app`, with Python verification dependencies, maturin, Rust and the locked crate dependencies available offline, run the isolated trial in temporary directories.

```bash
source .venv/bin/activate
out="$(mktemp -d)"
maturin build --manifest-path native/Cargo.toml --offline --locked --release -i .venv/bin/python -o "$out"
python -m pip install --no-index --no-deps --target "$out/trial" "$out"/*.whl
PYTHONPATH="$out/trial:." python -m pytest -q tests/native/test_sweep.py
PYTHONPATH="$out/trial:." PYTHONHASHSEED=0 python -B evidence/30/native/sweep.py > "$out/sweep.json"
```
