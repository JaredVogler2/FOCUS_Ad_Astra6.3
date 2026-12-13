# Weekly team evidence and game ratings

**In development · December 13, 2026 · Fixture · Demonstration · Game only**

The optional league reads published shift results. It cannot determine labor eligibility, scheduling priorities, pay, grades or customer cost. Its six synthetic teams have their own history, separate from the fleet benchmark. No live player cards or individual leaderboard are enabled.

## Reproduce a week

From `focus-app` with the application environment active, use an isolated fixture runtime. The test key in the demonstration is public and applies only to generated identities.

```bash
export FOCUS_MODE=fixture FOCUS_ROLE=gridiron
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
python tools/build_gridiron_demo.py --seed 2601027 --check
python -m focus.cli gridiron-league --setup fixtures/gridiron/demo_league.json
python -m focus.cli gridiron-league --setup fixtures/gridiron/demo_league.json
python -m focus.cli gridiron-evidence --week 2026-W36 --dry-run > "$FOCUS_RUNTIME_DIR/neutral.json"
python -m focus.cli gridiron-evidence --week 2026-W38 --dry-run > "$FOCUS_RUNTIME_DIR/unknown.json"
python -m focus.cli gridiron-evidence --week 2026-W39 --dry-run > "$FOCUS_RUNTIME_DIR/reconciliation.json"
python -m pytest -q tests/unit/test_gridiron_*.py tests/unit/test_policy_registry.py
```

The setup persists six franchises, 12 local weeks, 144 avatars and 156 synthetic people. It records 145 enrollment decisions and 289 roster entries, including a transfer. A repeat reports `unchanged`. The evidence command verifies setup and computes prior weeks in memory. Use `--corrected` to select the later source snapshot. A dry run never advances a published week.

## Evidence chain

- [Prerequisites and SQL permissions](preflight/README.md) cover the producer checks, migration 10, scoped retention and role restrictions.
- [Seed replay](seed.json) compares nine worker views with deterministic fixture history on SQL Server 2022. It checks weeks 1 and 5 during installation and checks the 12-week archive before and after a correction. The last read included 780 team shifts, 7,654 job outcomes, 6,896 goal units, 13,820 crew memberships and 211 defects. Only the current evaluation of each shift contributed. The physical source comparison disables the deliberate mismatch in the file reader.
- To reproduce on a disposable local instance run the command in [seed.json](seed.json) from the application directory. The [harness](seed.sh) owns the test database for this run. It restores an installed schema inside its disposable container. Never target a shared or operational database.
- The evidence service pools exact minutes via the canonical performance service. A 200/400 shift and a 100/100 shift yield 300/500 or **60%**. The five game attributes use bounded weekly changes and preserve exact source fractions.
- Torque's fourth week carries its previous ratings. A neutral evaluation with no goal and all quantities empty has no jobs to join. The evaluation remains in the team feed. A missing record for a shift with a goal still fails reconciliation.
- In week 6, one of Volt's ten shifts lacks a result, so all Volt ratings are withheld. An opted-out player receives no row. In week 7 a single extra minute in the file-only Steel probe causes R1 to fail. The SQL evaluator refuses the artificial discrepancy. Steel alone can differ on week 7 and on the next week's priors.
- The import test compares manufacturing evidence with the league enabled, disabled and physically absent. The three isolated interpreters use identical test clock ticks and a shared ephemeral signer. This checks byte equality while holding signing inputs fixed.

The independent SQL rating readback, replay and retention checks are being integrated. The next stage owns simulation and weekly publication. Feed coverage status and freshness must be checked separately when detecting corrections, since the specified source digest hashes row identities and values. None of these tests measure the full-density scheduling deadline.
