# Stage 02 verification, 2026-12-12

[149 domain tests](domain.txt) and [380 tests overall](tests.txt) passed under CPython 3.12.14. A fresh [domain import](import-seconds.txt) took 0.100 seconds. The [application import check](imports.json), no-site domain purity test and [lint](lint.txt) passed. [Execution history](../../docs/execution/STATUS.json) records changed paths, interfaces, commands and exits.

## Verified examples

- A04 and A90 domain checks passed. [Synthetic vectors](vectors.json) cover 50 different line numbers carrying the same order. They round-trip through a versioned envelope and a reversible index without merging. Different revisions, missing versus empty revisions and a forced ID collision are covered by [identity tests](../../tests/unit/test_domain_ids.py). This exercises identity only.
- The [golden JSON](../../tests/unit/test_domain_codec.py) combining native Unicode text, exact decimals, a reduced fraction and a microsecond timestamp has SHA-256 `6be7045f437e905d8274b9a56cf9b362a1d55a9b8934870bcf0e3ba0fc5794c2`. The separate job record and transport tuple hashes are in the vectors.
- New York 23:00–06:00 overnight shifts lasted 360 minutes on the spring change and 480 on the fall change. The 06:00 starts converted to 10:00 and 11:00 UTC respectively. Both due boundaries followed the full local due date. Exact money uses integer or fractional cents before presentation.
- [Contract tests](../../tests/unit/test_domain_plans.py) reject inconsistent validation coverage, scenario publication, out-of-order event clocks and unverified reports presented as verified completions. Goal membership and the grading revision are preserved. Unknown and zero remain distinct.

## Implementation boundary

The [reviewed readings](../../docs/execution/spec_conflicts/corrections/prompts_02_CANONICAL_DOMAIN_md.md) apply. SJ-07 uses the actual no-argument import checker plus a clean-process test. P02-24 assigns repositories to stage 04. Service interfaces describe future calls. Some future snapshot and candidate sections are immutable opaque data until their owning stages define the records. These checks do not run an optimizer, collect upstream changes, sign data or compute an official grade. There is no Rust module yet.
