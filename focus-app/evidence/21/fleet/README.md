# Three observation pulls on one synthetic fleet plan

The [receipt](receipt.json) covers a 50-aircraft, 800-job executable plan. First shift assigned 14 units of work to PROD-B on 12 aircraft. The other 38 had no first-shift assignments. They acquired no synthetic work observations, disposition changes or first-shift credits. The fixture assumes each assigned person worked each segment exactly as planned. It demonstrates evidence processing only. It cannot establish production performance, an official grade or capacity at 375,000 jobs.

| As of UTC on 26 Oct 2026 | New rows | Duplicate rows | Completed phases | Earned units | Earned standard person-minutes | Collection |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 13:10 | 24 | 0 | 4 | 6 | 540 | 7.116 s |
| 20:00 | 30 | 24 | 12 | 14 | 1,248 | 7.273 s |
| 20:05 | 0 | 54 | 12 | 14 | 1,248 | 7.144 s |

Two phases paused across a break. At 13:10 their first segments had verified progress and their final segments were still pending. The final completion of each phase earned only its remaining unit. The five required feed watermarks were still behind the 18:30 credit deadline on the first pull. All eight feeds reached the deadline by the second pull. Six were explicitly certified empty.

The [replay](replay.py) checks each event against its aircraft, phase and time, then matches every labor interval against the assigned mechanic, phase and segment boundaries. All 28 intervals for four named mechanics reconciled without overlap. No rows entered quarantine. There were no sequence violations, off-plan credits or disruption claims. Repeating each cutoff returned the same receipt. The later repeat preserved the history and earlier as-of results. Source and publication heads, committed publication revision, frozen goals and planning pipeline status stayed unchanged. The scheduler did no work during collection.

Collection timing covers the evaluator's JSON reader, reconstruction of sealed planning inputs, admission, derivation and receipt persistence. The repeat still reads the offered feed history and planning inputs. Separate timings include verification and same-cut replay. Feed generation and initial plan setup are excluded. The process peaked at 216,160 KiB using a temporary copy of a pristine published fixture.

## Reproduce

From `focus-app`, use `python -m evidence.21.fleet.replay > /tmp/fleet-observation.json`. The default setup creates one fresh [stage 20 fixture pipeline](../../20/fleet/trial.py) in temporary storage before observing it. To use a trusted unpublished test workspace containing `cold.json` and the untouched published runtime, add `--copy-plan /path/to/fixture`. This path copies the fixture journal and publication files without the signer key. The archived receipt used this copy option. Both modes check the [archived decision digest](../../20/fleet/fixture.json). Plan identifiers, frozen registry hashes, peak memory and elapsed times can differ between runs.

After optimizing snapshot replay, [a second run](repeat.json) on the same pristine plan saw the same 6, 14 and 14 earned units. Collection took 7.939, 6.094 and 5.967 seconds. These are single observations on a shared host.
