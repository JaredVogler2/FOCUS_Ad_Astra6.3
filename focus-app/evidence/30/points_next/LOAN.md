# What changes when one mechanic can cover both teams?

[Open the offline crew viewer](crew.html) · [Desktop](crew-1280.png) · [Mobile](crew-375.png) · [Results](loan.json) · [Verification](test_loan.py)

**Price the work across the shared crew once.** A qualified mechanic can make a lower-cost combination possible without adding a minute of staffing. Recheck the plan before issuing it. If a loan was unavailable at the cut, preserve the original plan and review the change before drawing any conclusions about the crew.

## Try the five-minute case

Download the HTML and open it locally. Select **5 minutes** and **Keep separate teams**. M1 can cover A, B and C. M2 can cover D, E and F. In this case M1 completes A and C and M2 spends all 60 available minutes on D. The two mechanics complete 110 standard minutes. Their work is optimal under the restricted assignments.

Now choose **Use shared plan**. M2 can also cover Team 1. M1 still completes A and C. M2 completes B and E with a five-minute walk between aircraft. Output falls from 110 to 105 minutes, but the fleet's conditional penalty falls by **$7,916.47**. The shared plan earns 100. When measured under that same shared opportunity, ACD would receive 88.2. If the plan was frozen under separate staffing, that 88.2 is hypothetical. The original crew's performance record stays intact.

With M2 free to move, select A, B and C. Two assignments put those jobs through the same handoff. Both receive 94.7. The viewer offers both ways to do the work and counts the outcome once. During this experiment the shared five-minute plan distributes 100 points among A (35.7), B (24.6), C (30.1) and E (9.6). The [allocation method](JOINT.md#three-checks-on-the-same-formula) averages each job's contribution over all orders of the completed jobs. Display tenths are assigned by largest remaining fractions. Shares explain one team-of-teams result. Using them as fixed job prices or mechanic rankings can reward the wrong decision.

## Results

The [driver](loan.py) uses the same [50-aircraft inspection problem](SLOTS.md) as the [two-team test](JOINT.md). These are three separate experiments. Each uses two mechanics available for the first 60 minutes of a 100-minute handoff window. No split jobs, overtime or extra people. Each job is on its own aircraft. The first assignment has no travel charge. Subsequent moves by these two mechanics cost a fixed number of minutes. Backup work and inspection times stay fixed in the comparison except for selecting the available QA slots. M2 can start at either team in the shared case. The original reserved backup slots, other prerequisites, 44 other aircraft, four protected inspection starts and individual delivery rates are held fixed within every comparison.

| Travel between jobs | Separate choices | Shared choices | Shared assignments | Separate plan | Shared plan | Extra cost if the loan is forgone |
| ---: | ---: | ---: | ---: | --- | --- | ---: |
| 0 min | 30 | 38 | 76 | ABD | ABCEF | $5,658.95 |
| 5 min | 25 | 35 | 60 | ACD | ABCE | $7,916.47 |
| 10 min | 25 | 33 | 53 | ACD | ABCF | $2,901.90 |

The plan minimizes cost first, then chooses more standard minutes at equal cost. In each case a cheaper alternative became available when M2 could cover both teams. All three attempts to reuse the restricted plan under expanded eligibility were withheld. A new frozen comparison is necessary. The study assumes that the entire joint crew is the scope under review. A mobile mechanic makes the two teams' independent menus unreliable.

Across 1,783 unequal-cost comparisons, the [single score](DECISION.md#calculation) favored the cheaper choice every time. Execution alone favored the costlier choice 276 times. Every shared assignment leading to the same completed jobs received the same result. No individual grade was issued. Each of the 38 distinct work sets used an independently checked lower bound and exact price for 50 inspection assignments. The browser test loaded the HTML offline and exercised all 189 assignments at each of seven widths. [Browser receipt](crew-browser.json)

The viewer uses the shared opportunity throughout. The separate-teams button selects the work from the restricted plan for comparison. It never changes the frozen reference. D-27 remains the stored demonstration. The example assumes a fixed handoff and that the mechanic's qualifications and release are known. The same work at different handoff times can have different economic consequences outside this experiment. The example establishes no worker evaluation policy, live saving or optimality for the complete factory.

## Reproduce

From the application directory, with project dependencies and Chromium available, run

```sh
python -m evidence.30.points_next.loan > /tmp/loan.json
cmp /tmp/loan.json evidence/30/points_next/loan.json
python -m evidence.30.points_next.crew_view
python -m evidence.30.points_next.check_crew /tmp
python -m pytest -q evidence/30/points_next/test_loan.py
```

See also [what happens when two delivery cohorts are combined](PERIOD.md).
