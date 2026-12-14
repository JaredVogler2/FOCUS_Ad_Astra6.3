# Weekly team game and replay

A synthetic six-team season closed with 31 games played and two withheld. A correction to Week 8 rebuilt standings through Week 10 and left Weeks 9 and 10 on their original rating runs. [The run receipts](season.json) record three weekly cuts, repeat checks, the retention counts and replay hashes. [Final standings and revisions](standings.json) contain the team results and the complete Week 8 ID chain. Neither file contains personal evidence.

This is an optional game fed by the canonical manufacturing records. Its scores, awards and randomness have no role in job priority, mechanics' assignments, employee evaluations or the cost objective. It runs after evaluation outside the pre-shift planning window. It does not count toward the 900-second scheduling benchmark.

## Replaying both grading policies

The original receipts, standings and timings below use `grading-demo-v1`. The current 60/40 demonstration uses `grading-demo-v2`. Grading policy changes affect the evaluation and rating run IDs that each game header references. [Replay checksums](grading_replay.json) record the policy, synthetic input manifest and 33 game headers for each version. The file and SQL tests require the current policy's exact checksum and all three original weekly receipts.

For this fixture, both policies produced the same scorelines, standings, 31 played games, two withheld games and sampled play and box score hashes after retention. The original policy reproduced the archived header checksum. The current run had different rating run IDs and a different header checksum. Other inputs may change the game outcomes.

The [v2 SQL Server verification](grading-v2-sql.txt) passed all seven integration tests in 96.02 seconds after setup and synthetic seeding. The SQL worker reproduced the v2 file checksum and regenerated 5,649 plays across 34 results including superseded revisions.

Run `python -m evidence.25.season --historical` from `focus-app` to regenerate the v1 inputs in a temporary directory and replay the original season. Run `python -m evidence.25.season` to replay the bundled v2 inputs. Each command verifies its own checksums and writes a fresh receipt to standard output. Elapsed times and archive sizes are measurements.

## What the demonstration shows

| Cut at noon UTC | Expected | Observed | File worker seconds |
|---|---|---|---:|
| October 22, 2026 | First ten weeks due | 28 simulated and two withheld. Week 11 still before cutoff. | 99.306 |
| October 23 | One Riveters correction visible | Week 8 rating revision 2, three new game revisions, updated standings receipts for Weeks 8–10 | 33.313 |
| November 15 | Complete two playoff rounds | Two semifinals and a final, season closed | 56.904 |

Each measured interval covers setup verification, worker binding and a pass over the eligible weeks. Each fresh worker recovered the same receipts on retry without advancing the fixture store. The initial setup, retries, assertions and retention trial are outside the times. The file archive occupied 1,257,427,815 bytes including immutable synthetic generations. That size does not represent browser memory.

Week 6 lacked a qualified Volt input. Week 7 contained the intentional one-minute Steel discrepancy described in [the evidence tests](../24/REPORT.md). Those two fixtures have no seed, simulated score, starting lineup or plays. The missing games count as unplayed. In Week 8 all three seeds were retained. Two play logs remained byte-identical. The Riveters–Wing log changed, while the final score stayed 26–6. The revised standings have new source hashes, with the same team order. Historical games and their earlier ratings remain addressable.

| Regular-season rank | Team | Wins | Losses | Ties | Unplayed | Points |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Flight | 8 | 2 | 0 | 0 | 16 |
| 2 | Wing | 6 | 4 | 0 | 0 | 12 |
| 3 | Torque | 5 | 5 | 0 | 0 | 10 |
| 4 | Steel | 4 | 4 | 1 | 1 | 9 |
| 5 | Riveters | 3 | 5 | 0 | 2 | 6 |
| 6 | Volt | 1 | 7 | 1 | 1 | 3 |

**Steel won the final 27–7 against Torque.** The regular-season table excludes playoff results. Team awards retain revocations and replacements. Person-level leaderboards remain disabled.

## Verification

| Case | Required behavior | Observation |
|---|---|---|
| A91 | Manufacturing stays independent | The step is outside planning. Disabling the game removes its evaluation step. An injected failure leaves the completed collection and evaluation rows unchanged. |
| A93, A104 | No play when ratings are unknown, valid schedule and playoff advancement | Two unknowns, 33 fixtures, 31 played. Directed tests cover byes, ties, higher-seed hosting and void advancement. |
| A94 | Replay is deterministic through restart and retention | The file test regenerated both Week 8 revisions of a fixture and the final after deleting 5,649 plays and 40,066 personal evidence rows from the active store. Every sampled play and box digest matched. |
| A105 | Reject malformed logs and crew references atomically | Negative controls include foreign players, incomplete lineups, altered plays, wrong score, winner and missing statistics. The fixture never commits partial games. |
| A106 | Calibrate probabilities using five rating differences | [50,000-game calibration](calibration.md) passed all five buckets with zero guard stops. Mean points per team were 18.83 and mean plays were 167.42. The outer buckets produced 20 and 17 underdog wins. |
| A107 | Resume after a crash, keep earlier revisions and handle late facts | Interrupting after the first of three games preserved that game on recovery. Duplicate keys recovered the original receipts. An expired correction request wrote nothing. |
| A110 | Preserve the team record when a person is erased | The file test removes the scoped synthetic person's evidence from the active generation. Retained team-only records and kickoff lineups still support replay. |

The game model omits penalties, timeouts, fatigue and formations. The simulation is deterministic entertainment. [Calibration data](calibration.json) tests the game distributions only.

## Run from focus-app

Use the development environment and an empty local scratch directory. The CLI binds the public demonstration identity key and the registered demo league in fixture mode only.

```sh
export FOCUS_RUNTIME_DIR="$(mktemp -d)"
export FOCUS_MODE=fixture
export FOCUS_ROLE=gridiron
python -m focus.cli gridiron-league --setup fixtures/gridiron/demo_league.json
python -m focus.cli gridiron-week --closed --as-of 2026-10-22T12:00:00Z
python -m focus.cli gridiron-week --closed --rebuild --as-of 2026-10-23T12:00:00Z
python -m focus.cli gridiron-week --closed --as-of 2026-11-15T12:00:00Z
python -m evidence.25.standings
python -m focus.cli gridiron-replay --fixture GFX-419c5d056d84dacc2c15a61e03788f7ec5eee9695f2cc2f8b4f301cfcd5b0e2b --revision 1
python -m evidence.25.season
python -m focus.cli gridiron-calibrate --games 10000 --seed 2601027 --out "$FOCUS_RUNTIME_DIR/calibration"
```

A single week accepts its ISO week such as `--week 2026-W40`. Set `--idempotency-key` for an explicit retry identity. The app role may enqueue a week with `--enqueue`. The gridiron worker runs it. Only the retention role may request `gridiron-erase --player GPL-… --request-id …`. The fixture identity key is unsuitable for live data. Logical removal from a fixture head leaves historical synthetic files on disk and does not change enrollment.

## SQL Server 2022 and CI

Run `bash evidence/25/verify_sql.sh` on a Linux host with local Docker and the verification environment. The script starts an isolated loopback instance with generated credentials, installs and exercises the schema, restores a fresh database and loads synthetic history. The [restricted season integration test](../../tests/integration/test_gridiron_week_sql.py) reads the same dated file streams for both backends and verifies the persisted SQL results against the file receipts. The [earlier input parity test](../24/REPORT.md) separately exercises the nine canonical SQL views.

[SQL verification](sql-checks.txt) records seven passing integration tests in 94.16 seconds. A separate database in the same disposable container upgraded through versions 1–11. The new migration rejected a mismatched approval and a second application made no changes. Verification found no drift.

A fresh SQL worker reproduced all three weekly receipts and the same digest of 33 current game headers as the file archive. Across original and revised results, 34 played games reproduced every play log and box score after a simulated purge of 5,649 plays. Two additional results were withheld. The test rolls back the scope-wide purge after checking the retained state. No other test league loses evidence.

A first attempt at event publication exposed a SQL Server character-class bug. The full identifier contains a hyphen. The original guard rejected that character at offset 25 of a valid key. [Migration 11](../../sql/migrations/0011_week_events.sql) puts the hyphen first in the allowed set and preserves the earlier migration input for replay. The weekly identity still has no direct write grant to the manufacturing outbox. Weekly events use one deduplication key per closed week and rating revision.

## Remaining limits

The production owner has not confirmed league activation or personal participation. Source credentials, live consent and authority controls, an authenticated browser and independent operational sign-off are outside this trial. An already-issued playoff bracket that conflicts with newly computed seeds fails closed. A bracket replacement policy is unresolved. A directed rebuild reports out-of-window changes without reopening history. The ordinary weekly pass rechecks only the active correction window.
