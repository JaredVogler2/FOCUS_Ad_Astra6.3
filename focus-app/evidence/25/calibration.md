# Synthetic Gridiron calibration

**Passed** · 50,000 games · Seed 2601027 · gridiron-sim-2

Each row uses opposite advantages at a bucket midpoint rounded to the nearest tenth. The underdog checks use the two outermost buckets (P25-19).

| Home / away tenths | Home wins | Losses | Ties | Mean points per team | P10 | P90 | Plays |
|---|---:|---:|---:|---:|---:|---:|---:|
| -151 / 151 | 0.002000 | 0.997200 | 0.000800 | 21.786600 | 0 | 48 | 167.357300 |
| -51 / 51 | 0.162800 | 0.804500 | 0.032700 | 16.993000 | 5 | 31 | 167.611600 |
| 0 / 0 | 0.477600 | 0.473700 | 0.048700 | 16.430000 | 6 | 27 | 167.465500 |
| 51 / -51 | 0.809700 | 0.157600 | 0.032700 | 17.169900 | 6 | 31 | 167.452600 |
| 151 / -151 | 0.997600 | 0.001700 | 0.000700 | 21.771050 | 0 | 48 | 167.193600 |
| All | 0.489940 | 0.486940 | 0.023120 | 18.830110 | 3 | 41 | 167.416120 |

| Tenths | Completions | Sacks | Turnovers/game | FG made | Two-point tries | OT rounds | Higher seed | Guard |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| -151 | 0.623194 | 0.055393 | 2.244700 | 0.756044 | 45 | 17 | 0.000100 | 0 |
| -51 | 0.594535 | 0.061206 | 2.485700 | 0.744701 | 649 | 660 | 0.006800 | 0 |
| 0 | 0.593081 | 0.061859 | 2.508900 | 0.734278 | 827 | 965 | 0.011600 | 0 |
| 51 | 0.596493 | 0.061381 | 2.471700 | 0.740521 | 657 | 645 | 0.007300 | 0 |
| 151 | 0.624132 | 0.055184 | 2.230100 | 0.753967 | 48 | 16 | 0.000200 | 0 |
| All | 0.606235 | 0.059026 | 2.388220 | 0.744929 | 2226 | 2303 | 0.005200 | 0 |

## Acceptance checks

- Pass · sample size
- Pass · home wins increasing
- Pass · outer underdog wins
- Pass · points per team
- Pass · plays per game
- Pass · completion rate
- Pass · sack rate
- Pass · turnovers per game
- Pass · field goal rate
- Pass · tie rate
- Pass · higher seed rate
- Pass · guard hits

Distribution targets use regulation counts in every bucket and across all games. Rates are fractions. Turnovers count interceptions and lost fumbles. Each tie also plays out as a playoff game. The higher-seed rate counts games still tied after overtime divided by all games.

Seeds use bucket and game numbers starting at one. The sampler keeps the same event, clock and avatar draws and skips replay formatting and hashes. Timeouts, penalties, fatigue and formations are outside this model.

Measured throughput was 321.859 games per second.
