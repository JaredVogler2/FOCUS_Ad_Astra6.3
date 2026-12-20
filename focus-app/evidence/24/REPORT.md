# Weekly team evidence and game ratings

**Synthetic stage checks passed · December 13, 2026 · Fixture · Demonstration · Game only**

The optional league reads published shift results. It cannot determine labor eligibility, scheduling priorities, pay, grades or customer cost. Its six synthetic teams have their own history, separate from the fleet benchmark. No live player cards or individual leaderboard are enabled.

## December 20 replay

[Recheck and recovery](../30/sql_recheck/README.md#gridiron-grading-policy-regression) records the grading v2 evidence, the unchanged team quantities and the fresh SQL and browser tests. The [v1 files](grading-demo-v1/) preserve the original policy's receipts.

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

The next stage owns simulation and weekly publication. Feed coverage status and freshness must be checked separately when detecting corrections, since the specified source digest hashes row identities and values. None of these tests measure the full-density scheduling deadline.

## Observed checks

| Case | Expected | Observed |
|---|---|---|
| A91 | Isolate manufacturing from the optional league | Identical manufacturing evidence with the league present, disabled and removed. The test fixed clocks and signing input. |
| A92 | Enforce access, enrollment and roster rules | The self and team lead gates rejected out-of-scope requests. SQL refused borrowed, overlapping and unenrolled entries. |
| A93 | Distinguish neutral work from missing or inconsistent evidence | Torque retained 84.6 in week 4. Volt had no result in week 6 and the injected Steel mismatch withheld its week 7 rating. |
| A101 | Enforce vocabulary and imports | The static and runtime checks rejected prohibited terms, component arithmetic and imports. |
| A102 | Pool team work before rating it | Adherence was 3/5 on two shifts. The Riveters worked example yielded 91.1 overall, 87.8 offense and 97.0 defense. |
| A103 | Filter consent before reading crew assignments | The live team spy observed no person reads. The fixture used 144 opted-in players before withdrawal and 143 after. |
| A109 | Reproduce exact receipts across stores | All weekly rows and hashes matched for weeks 1 to 6. Only Steel differed in weeks 7 and 8, including revision 2, as specified by P24-12. |
| A110 | Protect team evidence when erasing player history | SQL refused ad hoc deletion. Erasure removed 22 rows and the subsequent purge removed 3,006. All six team results and 30 receipts still verified. |

All six [producer prerequisites](preflight/README.md) were present after migration 10. The 60-key game policy passed type, ownership and validation checks. The [weekly comparison](parity.json) used real SQL reads under the restricted worker role. It captured the effective team view before each of the 12 synthetic snapshots advanced and kept only enrolled rows in memory. The [SQL write trial](store.json) independently used the fixture as input. Both paths produced the same first-week output hash. Repeating the write changed nothing. A faulty readback rolled back and a rejected run produced zero team rows. The retained team-only read succeeded after erasure. Reconstruction of the deleted player evidence was refused.

Run the combined parity, rollback, roster and retention test from the application directory on a disposable container.

```bash
bash evidence/24/seed.sh --empty -- python -m pytest -q -s tests/integration/test_gridiron_evidence_sql.py
python -m evidence.24.game --check
```

The [offline archive](game.json) has six teams, eight weeks and the original and revised eighth week. A late verified correction changed the Riveters from 98.2 to 98.3. The separate SQL test verifies pending ratings, with no promotion to a weekly head. Game ratings are for the demonstration only.
