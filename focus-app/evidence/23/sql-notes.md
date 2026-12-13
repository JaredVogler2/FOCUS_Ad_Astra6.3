# Recognition persistence on schema version 9

The synthetic exercise uses the existing `focus.RecognitionEvent`, `focus.BadgeAward` and `focus.vTeamXp` objects. Their installed permissions, keys, checks, column sizes and append-only guards already support the Stage 23 data. These notes clarify metadata in the frozen schema descriptions without changing the reviewed migration inputs or granting any privileges.

| Reference | Interpretation for this stage |
| --- | --- |
| P23-01 | The web reader, app and evaluator may read the scoped stream. Only the evaluator writes. The Gridiron worker has no grant on the stream. |
| P23-07 | An award has `DedupeKey = BaseKey + '#r' + revision`. A reversal uses `BaseKey = DedupeKey = 'correction:' + reversed.DedupeKey`, revision 1, and names the exact earlier award through `SupersedesRecognitionEventId`. A later re-earn has its own positive revision. |
| P23-11 | The badge period holds a shift ID, a production month in YYYY-MM for MonthlyChampion, or the release phase ID and graph revision for Firebreak. The badge record retains the team and period. |
| X-TEST-18 and A127 | The disposable SQL test uses distinct reader and evaluator principals. It checks repeated inserts, immutable history, reversal uniqueness, badge lineage, stale writes, the nonnegative display constraint and the XP balance after full reversal. |

The repository preserves an exact fraction in the canonical payload and compares the sum of the rounded display copies to the SQL view. For example, 761/35 XP displays as 21.742857. The reversal subtracts 761/35. The original value and its reversal remain independently readable.

Normal badge keys use `badge:<badge>:<team>:<period>`. For keys exceeding 217 ASCII characters, or requiring Unicode, the key uses `badge:<badge>:sha256:<digest>` with the digest over the canonical pair of team and period. This reserves room in the 240-byte base column for a ten-digit revision and its reversal. Stored team and period values remain unchanged. A field outside its storage limit is rejected before insertion.

Completion and gate records must use the canonical base for their one earning unit. Completion, gate, unlock and commitment entries each cite one GOAL evaluation with a permanent completed job record for every listed unit. A gate bonus also requires a planned origin. Badge mirrors must cite their corresponding badge and the verified evaluation lineage. The evaluator determines award eligibility and value from frozen facts. The storage test supplies controlled award values to exercise the ledger separately from those calculations.

One scoped lock covers each joint stream read or evaluator write. An evaluator can submit the stream counts and the GOAL evaluation heads used to derive the awards. If either has changed, a batch with new awards must be rederived. An exact replay leaves the original clock and evidence unchanged. The earlier evaluation commit survives a recognition write failure.

The file journal loads its complete synthetic scope. The SQL store filters teams before decoding events. A combined snapshot still holds the selected teams' event and badge histories in memory. These tests establish synthetic storage behavior and do not measure long-term production throughput.
