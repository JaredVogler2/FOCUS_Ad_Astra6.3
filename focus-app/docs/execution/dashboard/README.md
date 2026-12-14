# FOCUS dashboard preview

Open [index.html](index.html) in a browser that permits local HTML and JavaScript. The entire interactive design is in that one file. **Shift results**, **Recognition**, **Team game**, **Shift evidence** and **Fleet delivery** display archived outputs from synthetic runs. The other screens use separate illustrations. Viewing the file requires no sign-in, server, scheduler, external assets or database. Changes live in the current tab until reload or **Reset preview**. Keep real data out of the preview.

![Building director's view showing the scope controls, work trend, primary causes and position breakdown](overview.png)

## Explore fleet points

[Open the synthetic fleet points lab](https://focus-ad-astra.vercel.app/#choice) as the building director or planner. Select **AB**, then **ACF**. Both choices use 60 planned minutes. AB preserves a better QA allocation worth $1,425.12 across the fleet. Select **CDF** for a full 100 minutes of mixed work and compare **Plan**. Toggle individual jobs or choose one of 40 feasible sets. The job contributions account for every displayed tenth of the proposed score.

[![Two planned jobs earn 72.4 points under the experimental shared-QA calculation](choice.png)](https://focus-ad-astra.vercel.app/#choice)

[Mobile view](choice-mobile.png) · [Formula, evidence and limits](../../../evidence/30/points_next/DECISION.md) · [Reprice every option](../../../evidence/30/points_next/SLOTS.md)

The preview imports the verified six-job sample. It neither schedules work nor assigns an official grade. The [browser checks](hosted-browser.json) tested all 40 options at seven widths. Thirty in-memory range queries over 15,912 team-shifts took a median 12.85 ms and p95 of 15.4 ms. These exclude network and database latency.

The [live check](choice-live.json) on December 14, 2026 verified that all 262,784 bytes matched the sanitized export from commit `2cacc8f`. Chromium exercised 40 choices at seven widths and switched between both points dialogs. The [uncertainty test](../../../evidence/30/points_next/DECISION.md#what-if-the-pre-shift-assumptions-change) is separate from the fixed example shown on the site.

## Compare team points

[Open the team points lab](https://focus-ad-astra.vercel.app/#points) or use **Shift results → Team points lab** as Building director or Planning & data. The [offline generator](../../../tools/scoring_lab/points.py) uses the existing scoring functions to calculate nine examples. Each starts with the same four planned jobs. The lab leaves the scores, goals and experience points in the shift archive untouched.

[![A missed critical handoff replaced by extra work earns 95.0 points under the current demonstration and 82.5 under the proposal](points.png)](https://focus-ad-astra.vercel.app/#points)

| Outcome on a 400-minute plan | Current demo | Proposed |
| --- | ---: | ---: |
| All planned work complete | 100.0 | 100.0 |
| Critical handoff missed, 100 off-plan minutes spent, no verified extra completion | 75.0 | 75.0 |
| Critical handoff missed, 100 standard minutes of eligible extra work verified | 95.0 | 82.5 |
| Handoff protected, ordinary work replaced by the same extra completion | 95.0 | 95.0 |
| Kit delay approved for relief and all 300 feasible minutes completed | 100.0 | 100.0 |

Output contributes up to 80 points and plan adherence up to 20. For the handoff substitution, 300 planned plus 100 eligible extra minutes earn the full 80 output points and 15 adherence points. The proposal reduces replacement credit for those 100 minutes from 80% to 30%, a 12.5-point reduction. Only a discretionary sequence violation on planned work incurs a separate charge. The last example in the selector withholds the result pending classification.

The proposal is [SP-B3](../../../../docs/reference/15_SCORING_POLICY_DECISION.md), one possible setting for a pilot. It needs protection for quality and safety stops, review of the frozen critical designations and evidence that substitution is actually hurting flow. It has no grading authority.

Measure clock time spent off plan separately from verified standard work. Identify the successor, resource and earliest handoff affected. Only compare delivery cost for the same fleet and cut with a credible alternative that respects all constraints. If two teams clear the same delay, count the fleet benefit once. Avoid converting a forecast difference caused by new defects or material dates into team points.

In the separate [six-shift replay](../../../evidence/30/points_next/README.md) there were no off-plan completions to exercise substitution, and 68.4% of frozen minutes were marked critical. The team examples illustrate a proposed incentive. They cannot validate it for the plant.

On December 14, 2026 the [live verification](points-live.json) matched all 249,470 HTML bytes, checked nine scenarios at seven browser widths and reopened the comparison from Shift results. That receipt applies to the earlier export before the fleet experiment.

## Check shift readiness

[Open the timing comparison](https://focus-ad-astra.vercel.app/#readiness) or go to **Fleet delivery → CS722 risk → Shift readiness** as **Building director** or **Planning & data**. Compare the early lead view with the manager view after forecasting. Switch between CS722 and Control to see different job mixes. Waiting counts cover distinct assignments. Several reasons can apply to one assignment.

The [six runs](../../../evidence/30/board_next/README.md) used SQL Server, an authenticated lead and an authenticated manager at reduced volume. This static page exposes only anonymous totals. It cannot authorize dispatch. **Full fleet → Processing time** reports separate results at high density.

[![CS722 time to checked team assignments and fleet delivery](readiness.png)](https://focus-ad-astra.vercel.app/#readiness)

## Review CS722 risk and changing forecasts

[Open CS722 risk](https://focus-ad-astra.vercel.app/#risk) as **Building director** or **Planning & data**. The page groups three synthetic experiments. Controls change only the study beside them.

1. **When could rework arrive?** Choose the share at position 2 (CS722) and position 3. Compare 7, 14 and 21 days. With an illustrative 80% share, those two positions account for 33,600 of 42,300 possible repairs in the next 14 days. Only written repairs can enter a schedule.
2. **What changes on the floor?** Compare [five reduced forecasts](../../../evidence/30/horizon/CS722.md) at a fixed 80% share. Extra damage changes crew assignments without increasing cost. Longer work standards can affect delivery. No prior plan was protected in this study.
3. **How many delivery dates are known each shift?** Select any of [six consecutive shifts](../../../evidence/30/horizon/SHIFTS.md). On October 26 shift 2, one job has an undated shortage, 51 cannot keep a prior start and 218 wait for predecessors. The fleet total is unknown. Shift 3 returns to 50 known finishes. Each shift keeps its original grading baseline.

[![Workload by position, assignment changes and forecast coverage over six shifts](risk.png)](https://focus-ad-astra.vercel.app/#risk)

## Review the 50-aircraft forecast

[Open Full fleet](https://focus-ad-astra.vercel.app/#fleet) as the building director. **Fleet delivery** opens this view by default. The [underlying synthetic study](../../../evidence/30/dated/README.md#full-density) places every released job when all part dates are known. The preview sends 50 aircraft summaries to the browser and keeps the 214,697 job records off the public site.

1. Compare 70,143 executable placements with 144,554 holds. The forecast can reserve future work after material and predecessors are expected. The mechanic must still check readiness before starting.
2. Filter to 33 late aircraft and sort by cost. Open 1232 for the highest cost. Sort by minutes to see 1222 first instead. The daily rates differ. Each detail shows four station loads, released baseline and written rework, CS744 unload, the grace period and the price basis.
3. Choose **Processing time** to see 1,881.247 s to prepare the inputs, 2,752.662 s through executable validation including inputs, and another 2,404.488 s for the forecast. All three SQL cut-to-display attempts at this volume missed 900 s. The full-volume file forecast is an independent study.

[![Conditional forecast for all 214,697 released jobs across 50 aircraft](full.png)](https://focus-ad-astra.vercel.app/#fleet)

## Trace an eTRAC shortage to delivery

[Open the hosted dashboard](https://focus-ad-astra.vercel.app/) or [start at the reduced eTRAC example](https://focus-ad-astra.vercel.app/#forecast). On a phone use the page selector. On a desktop select **Fleet delivery** as **Building director** or **Planning & data**. Choose **eTRAC forecast**.

1. Select **Late only** to see the 23 late lines. Sort by cost or minutes. Open a line to see the rate, penalty clock and conditional finish.
2. Choose **Trace a part to its next job**. The example follows kit KIT-0-3-01 to two jobs on line 1201. A date-only estimate of October 29 lets the forecast place work at midnight on October 30. The mechanic still needs confirmation of receipt.
3. Choose **SQL timing & recovery** to [compare the cold, recovered and warm runs](timing.png) against the 900-second target. Compare **First trial**, **Second trial** and [**Rust trial**](../../../evidence/30/dated/README.md#sql-trial-with-rust-and-verified-input-reuse) on the same 3,040 jobs. The [archived trial](../../../evidence/30/dated/README.md#published-50-aircraft-study) used a separate SQL application. The exported preview makes no database calls.
4. Compare 3,040 jobs forecast with 2,299 executable at the cut. The rest are waiting for parts or a predecessor. The [dated study](../../../evidence/30/dated/README.md) uses reduced volume across 50 aircraft. **SQL rehearsal** shows a separate 800-job run.

[![Executable, held and conditional work and delivery cost by line](dated.png)](https://focus-ad-astra.vercel.app/#forecast)

The Vercel site is a public design preview. Role selection simulates visibility. Anyone with the URL can inspect its embedded examples. The only file deployed is a synthetic HTML export with anonymous carrier labels. It has no workplace connections, credentials, production data, backend or persistent actions. Use the authenticated application for the [publication and access tests](../../../evidence/30/REPORT.md).

### Rebuild and check the public copy

Run from `focus-app/` with a new output directory. The exporter verifies the dated summary against the checked-in synthetic archive. It stops if a required check was skipped, a job was omitted from the forecast or a displayed cost no longer reconciles.

```sh
python docs/execution/dashboard/dated_data.py
python docs/execution/dashboard/trial_data.py
python docs/execution/dashboard/hosted.py /tmp/focus-preview
curl -fsSL https://focus-ad-astra.vercel.app/ -o /tmp/focus-hosted.html
cmp /tmp/focus-preview/index.html /tmp/focus-hosted.html
python docs/execution/dashboard/check.py --hosted /tmp/focus-hosted.html
python -m pytest -q docs/execution/dashboard
```

The [public Shift readiness check](readiness-live.json) on December 14, 2026 returned HTTP 200. The 240,737 bytes exactly matched the local export with SHA-256 `3cb1fb7e8afea5b4e7babec9629ea62ef7a6f5599aecaa97217176c69a2b0a2d`. Chromium opened both profiles on the hosted route at seven widths from 320 to 1,440 px. These are public synthetic summaries. The authorized lead and manager sessions ran separately against the disposable SQL database.

Before adding Shift readiness, on December 14, 2026 the public URL returned HTTP 200 and matched the generated HTML byte for byte. The hosted HTML was 237,685 bytes with SHA-256 `309f3e39f99fd3cc041278d5fde1f733c5a98c2287bb50926dc01a4d36254fa9`. Chromium checked the live CS722 link at seven widths from 320 to 1,440 pixels, including five alternative forecasts and all six successive shifts. [The identical local export](hosted-browser.json) passed 98 role and layout combinations with no additional network requests. These tests do not time the production pipeline.

## Read a historical shift result

As **Building director** or **Planning & data**, open **Shift results**. Both samples show the first shift on 26 October 2026, evaluated with evidence known by 20:00 UTC. The aircraft count identifies the source fleet for each separate plan. Scores apply only to the listed teams and shift. The scoring policy has no owner approval. These demonstration results have no authority for employee evaluation or pay.

![Three team results with frozen, added, excused, expected, credited and missed minutes](results.png)

The [six-aircraft archive](../../../evidence/22/dashboard-six.json) starts with 1,068 frozen standard person-minutes. Adding 180 minutes and excusing 240 leaves 1,008 expected. Crews earned credit for 242 minutes and missed 766. Of the missed minutes, 458 have no reason on record. Six claims await review. These claims can overlap and have no effect on expected work until approved.

* Select **PROD-B** to see the [evidence behind its result](results-team.png). Two minutes earned credit. The team has zero minutes of work with unknown disposition, yet a sequence event lacks a confirmed classification. That leaves the sequence charge unknown. The team score and the combined score are withheld. QA's known zero stays visible.
* Choose **How scoring works** to see the demonstration weights. The evaluation service pools exact minutes before scoring, including minutes from teams missing a score. The dashboard uses the stored score and shows pending work separately from pending claims.
* Choose **50 aircraft** to view the [second archive](../../../evidence/22/dashboard-fleet.json). The only team evaluated in this sample is PROD-B. All 14 units earned credit, totaling 1,248 minutes. The 100.0 demonstration result says nothing about completion elsewhere in the fleet.

The [exporter](performance_data.py) checks the synthetic fixture source, aircraft census, policy and current evaluation revision. It reconciles each team's total with the retained unit evidence before publishing grouped counts and minutes. The archive excludes names, person and job identifiers, claim text and raw observations. Anyone with this HTML file can inspect the embedded totals. Production use requires role and scope enforcement on the server.

To refresh both data files, set `SIX_RUNTIME` and `FLEET_RUNTIME` to the completed synthetic fixture runtimes with Stage 22 evaluation evidence still available. Run these commands from the application directory.

```sh
.venv/bin/python docs/execution/dashboard/performance_data.py --runtime "$SIX_RUNTIME" --aircraft 6 --out evidence/22/dashboard-six.json
.venv/bin/python docs/execution/dashboard/performance_data.py --runtime "$FLEET_RUNTIME" --aircraft 50 --out evidence/22/dashboard-fleet.json
.venv/bin/python docs/execution/dashboard/performance_data.py --embed
.venv/bin/python docs/execution/dashboard/performance_data.py --check
.venv/bin/python -m pytest -q docs/execution/dashboard/test_performance_data.py
```

The final two checks work from the saved files alone. Run the browser checks below after a refresh.

## Trace team recognition to the work

In **Building director** or **Planning & data**, open **Recognition**. The [activity archive](../../../evidence/23/dashboard-recognition.json) covers ISO week 2026-W44 through 26 October at 20:00 UTC. Each sample contains one shift. Team experience points (XP), levels and badges are provisional. They carry no weight in scoring, compensation, qualification or scheduling.

![Two teams with level progress and four recorded events linked to their shift results](recognition.png)

* Select **Dependency cleared** on line 1301. The verified completion earned PROD-A 48 XP. Clearing the last mandatory predecessor for another job is recognized separately with zero additional XP. An approved excusal also earned zero. These three events count as two awards in the weekly review because excusal decisions are excluded.
* Filter by **PROD-B**. The two-minute verified unit earned 0.4 XP. Select **View PROD-B shift result** inside the event to see why an unresolved sequence classification withholds the demonstration score. QA has no recognition records in this sample.
* Select **50 aircraft**. Its only team with recorded events has 249.6 XP. Use **All event types** to isolate the 14 verified completions and 12 dependency releases. Neither sample produced a badge or weekly alert. The activity filters leave cumulative team totals unchanged.

The [exporter](recognition_data.py) reads the scoped recognition report and checks it against individual team reads and retained shift evidence. It includes only synthetic job labels, line numbers and selected event details. No person, internal unit identifier or raw evidence appears in this panel. Any reader can switch roles in this standalone file. Set `SIX_RUNTIME` and `FLEET_RUNTIME` to the completed Stage 23 fixture roots for regeneration. The last two commands use only saved files.

```sh
.venv/bin/python docs/execution/dashboard/recognition_data.py --six "$SIX_RUNTIME" --fleet "$FLEET_RUNTIME"
.venv/bin/python docs/execution/dashboard/recognition_data.py --check
.venv/bin/python -m pytest -q docs/execution/dashboard/test_recognition_data.py
```

## Compare six fictional teams

As **Building director** or **Planning & data**, open **Recognition → Team game**. This is a separate eight-week synthetic Flight League. The viewer reads the team archive only when you open it. Returning to recognition keeps your selected fleet and filters. The league cannot change production plans, shift results, XP, pay or work assignments. There are no individual players, leaderboards or live connections in this view.

![The week 8 Riveters correction next to all six weekly team ratings](game.png)

On [mobile](game-mobile.png), selecting a team jumps to its evidence. **Back to teams** returns to your selection. The eight weeks cover ISO weeks 33–40 of 2026. In the desktop history, gaps indicate missing ratings and hollow markers indicate a carryover.

* **Week 4** shows Torque with no planned work. Its 84.6 rating carries forward from week 3. The archive has no new sample.
* **Week 6** shows Volt with one unresolved team shift out of ten. The team rating stays unknown even though the recorded inputs pass six consistency checks.
* **Week 7** shows Steel with a deliberate discrepancy between job minutes and team totals in the synthetic fixture. Check R1 fails and the viewer withholds the rating. Weeks with withheld ratings never serve as prior values.
* **Week 8** opens on the revised Riveters result. Toggle **Original** and **Revised** to see an additional verified completion restore 60 minutes of credit. Expected minutes remain 30,720. The overall rating moves from 98.2 to 98.3.

**Source receipts** shows nine fields in standard person-minutes, the six checks, four source row counts and five source digests. Quality and sequence use shares free from the recorded issue. **How ratings work** explains the relationship between the five measures and the game ratings. The reader displays stored ratings and formats the archived ratios without computing production results.

The [team archive](../../../evidence/24/game.json) is generated from the Stage 24 fixture. The [offline exporter](game_data.py) accepts only the six synthetic teams, expected weekly states, and a fixed set of fields for this demonstration. Anyone with the HTML can inspect its embedded team data. The role switcher demonstrates visibility only. For a saved archive, run the following checks from the application folder. To refresh the demonstration, omit `--check` from both commands, then run the browser checks below.

```sh
.venv/bin/python -m evidence.24.game --check
.venv/bin/python docs/execution/dashboard/game_data.py --check
.venv/bin/python -m pytest -q docs/execution/dashboard/test_game_data.py
```


## Compare work with a frozen shift

As **Building director** or **Planning & data**, open **Shift evidence**. The [archived observation run](../../../evidence/21/REPORT.md) is a separate six-aircraft example. Toggle minutes and units, then open PROD-A. The team started with four units totaling 550 standard person-minutes. A new job added 180 minutes. One unit earned 240 minutes. A separate unit worth 240 minutes was excused by a reviewer. That unit still appears among the four unfinished units.

![Shift evidence with three teams, issued work, approved additions, completions, claims and data quality](observation.png)

The [archive](../../../evidence/21/observation.json) includes the earlier nine records among the 14 admitted. One invalid claim of verification was quarantined. Missing evidence and unclassified violations need resolution before official grading. To refresh the example run `python -m evidence.21.replay --out evidence/21` and `python docs/execution/dashboard/check.py --embed-observation` from the application directory, then run the browser checks below.

## Inspect the pre-shift SQL results

As **Building director** or **Planning & data**, open **Fleet delivery**. The [two SQL trials](../../../evidence/20/fleet/README.md) used 50 aircraft, 800 jobs and 105 named workers. The view reads their saved timings and verification results. The 50 projected finishes and prices come from the reference plan with the same executable decision digest. Use **All steps** to compare processing times or **Late only** and line **1301** to trace $23,266.77 to 520 late minutes and a model-average daily rate. Table filters leave fleet totals unchanged. Other screens, including the digital twin and support queues, use separate illustrative scenarios.

![Synthetic SQL runs and aircraft cost drill-down](fleet.png)

The [data generator](fleet_data.py) checks both SQL receipts, agreement with the fixture, and the independent calculation for each line. From the application folder run `python docs/execution/dashboard/fleet_data.py --check` to detect a stale preview. Omit `--check` to refresh the embedded 14.4 KB JSON from the archived evidence. This local file contains synthetic rates visible to anyone who downloads it. Role switching only changes the interface. The application still requires server-side authorization, publication checks and a measured display before operational use.

## Try three decisions

1. **What did crews finish?** The initial week covers 19–25 October 2026 in Building A. Crews verified 85,575 of 99,540 planned standard person-minutes. Select **How to read this** to see 98,235 frozen minutes and 1,305 approved additions. Select **Late parts & kits** for the missed work behind the largest cause. Select **Position 2**, then **Interiors**, then **Shift** to see 585 verified and 45 unfinished minutes. **Compare periods** holds scope and shift filters constant across equal numbers of days. The chart's expandable table gives exact values.
2. **Who can help?** Under **Preview as**, choose **Production mechanic**, open **Line 1301 · B42** and report unfinished predecessor **A19**. Switch to **Industrial engineering** and acknowledge the new report. The lead can see that acknowledgment. Report a kit on C11 to see one incident shared by **LSCC** and **Supply chain**. A missing tool goes to LSCC alone. The example rework tag goes to **Liaison engineering** and **Quality assurance**. Inspect existing reports I-101 and I-102 to see why clearing just the kit may leave C08 blocked.
3. **Which calls are actionable?** Choose **Quality assurance**. Two ready calls have evidence, two projected calls depend on production and one call is on hold. Open **Blockers** from the workspace menu for routed support requests. In **Digital twin**, compare observed facts, the frozen plan and conditional projections. **Capacity** shows roster and qualification risks. **Claim review** shows two pending claims from the prior day.

## Which intervention protects delivery?

Choose **Supply chain**, **Liaison engineering** or **LSCC**. Their starting queues have three shortages, three tags and four material or tool requests respectively. Filter by position, lateness, missing evidence, shared blockers or acknowledgment. **How priority works** explains the example order. Default priority puts missed handoffs before predicted misses, unknown arrival times and other work. Within a group, it prefers a lower conditional change in fleet late cost, then more downstream jobs, earlier need time, older reports and ID. A different sort helps answer a different question. For example, **Need time** puts K8 first because its unconfirmed receipt threatens a 10:05 handoff.

![Supply chain queue showing a late kit, a part competing for shared transport and an unknown arrival](shortages.png)

Open **Kit K4**. The kit and tag T9 both block C08 on line 1301. Clearing either one alone could release nothing. The same **joint** illustration appears under both reports. The directory of eight original reports covers seven distinct jobs. Never add changes across reports. Additional reports against the same job withhold its comparison until the new conditions can be checked.

| Independent synthetic what-if | Assumed change to late minutes | Conditional change to fleet cost |
| --- | --- | --- |
| Expedite K4 and resolve T9 together | Line 1301 improves by 40 minutes. The shared inspector leaves line 1309 waiting 15 minutes. | $1,500 lower |
| Advance P17 on a shared cart | Line 1306 improves by 15 minutes. Line 1327 loses 20 minutes. | $500 higher |
| Bring forward T14 review | Line 1308 improves by 30 minutes. Line 1320 loses 5 minutes. | $625 lower |
| Confirm K8 or T18 | Timing and downstream scope are missing. | Unknown |

The specialist view shows the fleet change only. Switch to **Building director → Blockers → I-101** for the invented line rates. Post-grace late minutes cost the daily rate times minutes divided by 1,440. The K4 and T9 illustration combines a $2,000 reduction on line 1301 ($72,000 × 40 ÷ 1,440) with a $500 increase on 1309 ($48,000 × 15 ÷ 1,440). Inputs are assumed minutes already beyond CS744 unload date plus two full local calendar days. Other finishes and commitments are assumed fixed. No optimization, feasibility check or validated savings estimate underlies these what-ifs.

## How to interpret the numbers

- History covers 663 local production dates from 1 January 2025 through 25 October 2026, eight fixed teams, four positions and three shifts. Choose a shift, day, week, month, quarter, year or custom inclusive dates. The presets use completed periods. Overnight shifts stay with their start date.
- Each team-shift has one generated obligation and at most one primary cause. The completion percentage divides pooled verified on-plan minutes by pooled planned minutes. It describes physical progress only. There is no official grade, relief decision, performance ranking or assessment of an individual.
- The history calculation generates one record at a time and keeps totals by scope, six reason groups and up to 14 time buckets. Detail views show up to 20 recent misses. The final bucket can be shorter. Read the exact dates in the table before comparing bucket totals.
- The current shift is a separate scenario for 26 October 2026. Its reports never revise closed history. Acknowledgment does not clear a hold, release work or rerun the plan. Attributing savings to a specific intervention requires comparable, validated fleet scenarios.
- The 14 personas demonstrate different starting views. Any reader can switch personas. There is no security boundary, operational authority, external message, persistent audit trail or real dispatch. The [dashboard brief](../ROLE_DASHBOARDS.md) describes required production controls, including server-side permissions, verified projections, complete scope, evaluation revisions, coverage, paged results and memory budgets.

## Historical query experiment

The [separate SQLite experiment](ranges/README.md) measures long date ranges over 375,000 synthetic jobs, bounded detail pages, revision handling and exact scope filters. The interactive prototype runs entirely in the browser. The two measurements cover separate parts of the proposed application.

## Reproduce the checks

From the application directory, use an environment with Playwright for Python and Chromium installed.

```sh
.venv/bin/python docs/execution/dashboard/check.py --screenshots /tmp/focus-role-preview
```

The script reads the local file into a blank headless browser page. The test environment blocks direct file-URL navigation. No HTTP server is required. The script fails on page errors, console errors or network requests.

On 13 December 2026, Chromium 156.0.8078.79 passed all 98 combinations of 14 personas and widths of 320, 375, 390, 820, 1060, 1280 and 1440 pixels, with no page overflow or network requests. Additional checks exercised scope changes, date validation, period comparisons, chart values, keyboard dismissal, full-history reconciliation, rejection of cross-aircraft references, duplicate reports, queue routing, independent acknowledgments, QA filters and reset. Specialist checks exercised priority and time sorting, urgency and position filters, co-blockers, hidden rates, spillover arithmetic and withholding a what-if after a new report.

An earlier run measured a **43.3 ms median and 265.2 ms p95** across 30 warm in-page aggregations of 15,912 synthetic team-shifts after two warm-ups on a shared machine. The preceding run measured 57.1 ms median and 162.1 ms p95, illustrating variability. The test measures JavaScript summation only. Retrieval, grading, rendering, concurrency and peak memory were outside this measurement. These figures provide no evidence for a fleet run, SQL latency, an accessibility audit or production readiness.

The stage 20 run exercised the fleet view at seven additional widths, checked late-only, model and price filters, inspected line 1301 and both timing receipts, and checked navigation by role. Chromium made zero network requests. The same 30 warm history trials had an 18.7 ms median and a 34.9 ms p95 on that run. These browser timings exclude operational queries, network time and scheduling.

The [stage 21 check](../../../evidence/21/browser.json) exercised the archived observation view across seven widths. The six open reviews link three teams to two causes. Five require Industrial engineering and one needs a manager. The preview embeds grouped counts only. In this run the illustrative history loop took 22.3 ms at the median and 34.7 ms at p95.

The [stage 22 check](../../../evidence/22/dashboard-browser.json) checked both result samples at seven widths from 320 to 1440 pixels, all 14 role menus, the four team records and the scoring explanation. The browser issued zero network requests. The history timings in this receipt apply only to the separate illustrative history loop.

The [stage 23 check](../../../evidence/23/dashboard-browser.json) exercised both recognition samples across seven widths, all role menus, the 30 stored event values, team and event filters, keyboard dismissal and links to the matching shift results. Chromium issued no network requests.

The [Stage 24 check](game-browser.json) exercised eight weeks with both revisions of week 8, six teams and all 14 role menus. It compared each team's overall rating with the saved archive across 63 revision and width combinations. It checked withholding, carryovers, correction details, source digests, mobile focus, return to recognition and role changes. Chromium issued zero network requests.
