# How much of a completed job's credit belongs to its prerequisite?

**Use the fleet result for the score. Share credit between interdependent jobs to explain how it was earned.** In the [two-shift study](RECURRING.md), gate G on line 1201 must finish before A can start. If all four planned jobs finish, an explanation that always adds G before A assigns G only 0.9 points. Allowing both jobs to share their joint benefit gives G 19.5 points. Both explanations start from the same 100-point team result.

[Offline comparison](period.html) · [Phone](period-375.png) · [Desktop](period-1280.png) · [Exact shares](credit.json) · [Calculation](../../../tools/scoring_lab/precedence_credit.py) · [Tests](test_credit.py)

| Planned and completed job | Predecessor first | Share joint credit |
| --- | ---: | ---: |
| B | 29.2 | 29.2 |
| G, required for A | 0.9 | 19.5 |
| A | 37.4 | 18.7 |
| D | 32.5 | 32.6 |
| **Total** | **100.0** | **100.0** |

## What to try

Select **Miss B in shift 1**, then **Substitute E in shift 2**. The first history earns 69.0, the second 39.5. Charging for a repeated delay twice reverses their ordering, masking $15,291.28 in extra projected fleet cost. Select **Miss the prerequisite**. Without G, A vanishes from the second shift's eligible menu. Its backup still respects the same aircraft's finish-to-start constraint. The new plan for the second shift is D and E. The first shift retains its original obligations.

Select **Complete both plans** and switch the attribution buttons. Watch the points on G and A. Total points and fleet cost stay fixed. Shared credit is the default explanation in this offline study. The two ways of dividing points illustrate a value judgment about how to recognize enabling work.

## Method

First compute the [single score](DECISION.md#calculation) for each feasible history from one terminal fleet cost and the frozen verified work. Every shift uses the plan issued for that history. To explain a particular outcome, consider only the jobs actually verified. Begin with zero points for no work. The contribution of a job is the increase in the period score when its evidence is added, averaged over the following orders.

* **Predecessor first** averages over all orders in which every prerequisite is present before its successor. The last job in a chain can receive most of the credit for work that required the whole chain.
* **Share joint credit** averages across all orders of reviewing evidence. At each step, only count jobs whose prerequisites are also supported, including indirect predecessors. If A's evidence is seen first, A earns nothing until the reviewer also sees G. The joint benefit then appears when G is added. These are explanation orders. The production dependency remains G before A in every priced history.

Use the number of ways to reach each subset and to finish the remaining order to weight the increase. This evaluates at most 1,024 subsets for ten jobs, instead of walking 3,628,800 orders. For a chain of interdependent jobs, this also requires a complete record of which prior obligations were already satisfied. Cycles, missing predecessors, missing scores, decreasing points on adding work and sets larger than ten stop the explanation. The underlying score remains independent of this optional detail.

In [all 57 histories](recurring.json), a separate enumeration of permutations matched each exact share. For the 15 histories containing both A and G the shared method credited G more. Both methods agreed in the other 42. A four-job branching dependency yielded 25 points per job when all four were essential for any benefit. The [browser checks](period-browser.json) reconciled every displayed tenth to the total, including 798 combinations of history, attribution and viewport. Rounding distributes remaining tenths by fractional remainder and job ID.

## Limits

Job shares are conditional explanations. A fixed price on G, A or any other job could conflict with a new fleet optimum. The same G has different shares depending on what follows it. Never sum these shares across overlapping periods, use them as mechanic grades or let them influence dispatch. A judgment about fault requires independent blocker evidence. These synthetic experiments do not approve a scoring policy. D-27 remains the recorded demonstration. The research scorer is offline and requires reviewed, comparable choices. It does not enumerate the entire fleet backlog or rerun the live scheduler during a shift.

From the application directory, rebuild the archived demonstration with the following commands. Browser tests require Chromium and Playwright.

```sh
python -m evidence.30.points_next.recurring > /tmp/recurring.json
cmp /tmp/recurring.json evidence/30/points_next/recurring.json
python -m evidence.30.points_next.credit > /tmp/credit.json
cmp /tmp/credit.json evidence/30/points_next/credit.json
python -m evidence.30.points_next.period_view
python -m evidence.30.points_next.check_period /tmp
python -m pytest -q evidence/30/points_next
```
