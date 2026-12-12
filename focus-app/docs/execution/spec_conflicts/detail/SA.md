# SA — differences noticed while answering the owner's economics addendum of 2026-12-04

Checked: read completely. Findings recorded: 2 (confirmed 1, confirmed in part 1, refuted 0, not yet second-read 0).

**What was read:** Two differences noticed while the owner's economics addendum of 2026-12-04 was answered and not already in the ledger: the printed rate spread among customer pairs with open orders (recomputed from the rate table and the open-order counts), and the per-aircraft columns of the Economics and Management views (API page widget lists against the stage-27 prompt and the page's own operation rows). The other differences met on the way were already recorded by other units (Y01-01, Q12-07, R09a-12, Q12-03).

<a id="sa-02"></a>
## SA-02 — Page 11's Economics and Management widget lists name fewer per-aircraft columns than prompt 27 builds; the data already carries them

*editorial — other effects or no operational change; confirmed in part; third reading: stands in part*

The screen description for the economics and management screens lists a few columns per aircraft; the build instructions list more (aircraft line, model and customer, open jobs, finish, daily rate, due, minutes late). All of those values are already delivered to the screen, and who may see costs is unchanged. Only the wording should be aligned so a reviewer does not strip the extra columns.

- **A** [`docs/reference/11_UI_AND_API.md:620`](../../../../../docs/reference/11_UI_AND_API.md#L620): `per-line unavoidable / controllable / marginal one-day cost, cost state and reason; criticality table (state, cost per`
- **B** [`prompts/27_OPERATIONAL_DASHBOARDS.md:224`](../../../../../prompts/27_OPERATIONAL_DASHBOARDS.md#L224): `per-line table (rate, due, finish, minutes late, unavoidable, controllable, marginal one-day cost, cost`
  - also (A) [`docs/reference/11_UI_AND_API.md:530`](../../../../../docs/reference/11_UI_AND_API.md#L530): `cards Fleet (per aircraft: finish state, due, minutes`
  - also (B) [`prompts/27_OPERATIONAL_DASHBOARDS.md:113`](../../../../../prompts/27_OPERATIONAL_DASHBOARDS.md#L113): `Cards: Fleet table (line, model · customer, open jobs, finish state, finish, due, minutes late, cost state,`
  - also (B) [`docs/reference/11_UI_AND_API.md:352`](../../../../../docs/reference/11_UI_AND_API.md#L352): `lines[{line, rate_authority, daily_rate_cents, due_utc, finish_utc, minutes_late, controllable_cents, unavoidable_cents, marginal_day_cents, cost_state, reason}]`
- **What depends on it:** Which columns the two per-aircraft tables show. Every extra column the prompt names is already returned by the operation the view reads (page 11 line 352 for /economics, line 325 for /fleet), so no data is missing; only the page's widget list is shorter than what stage 27 is told to build, while the page says the prompts implement exactly what it says.
- **If the wrong side is built:** A reviewer checking stage 27 against page 11 could flag the extra columns as out of spec, or an implementer could drop them; no data or access change.
- **Recommended reading:** both readings can stand together once the wording is aligned. Page 11 (rank 5) owns the views and its own operation rows (§7.3/§7.5, lines 325 and 352) already carry the prompt's columns; aligning the widget lists changes nothing built.
- **Smallest correction:** docs/reference/11_UI_AND_API.md line 620: 'per-line unavoidable / controllable / marginal one-day cost, cost state and reason' -> 'per-line table (rate, due, finish, minutes late, unavoidable, controllable, marginal one-day cost, cost state, reason)'; lines 529-530: 'Fleet (per aircraft: finish state, due, minutes late, cost state, criticality)' -> 'Fleet (per aircraft: line, model · customer, open jobs, finish state, finish, due, minutes late, cost state, controllable cost or withheld, criticality)'.
- **Second reader:** Both passages describe the same stage-27 views. Page 11 line 3 says prompt 27 implements exactly what the page says, yet its Economics widget list (line 620) names only unavoidable/controllable/marginal/cost state/reason and its Management Fleet card (lines 530-531) omits line, model/customer, open jobs, finish and controllable cost, while prompt 27 lines 113-114 and 224-225 list them. Every extra column is already returned by the operations the views read (page 11 line 325 /fleet incl. controllable_cost_cents gated by economics_visible; line 352 /economics), and the withheld rule is unchanged, so no observable behavior or access differs: the page list is a shorter summary. Stands only as an editorial mismatch with the 'exactly' claim.
- **Third reader:** Both passages describe the same stage-27 views. Page 11 line 620 and lines 529-531 list fewer per-aircraft columns than prompt 27 lines 113-114 and 224-225, but every extra column is already in the page's own operation data (line 325 /fleet, line 352 /economics) and the withheld rule is the same. The widget list is a shorter summary, not an opposite rule; only the page's 'implement exactly' claim (line 3) makes the shorter list look binding. Stands as an editorial mismatch only; nothing observable changes, so matter is NONE.

## Reports folded into another entry

- SA-01 — The rate spread "among customer pairs with open orders" is printed as 1.8×; recomputed from the rate table it is 1.575× (1.83× only when pairs with no open orders are counted) → see [R09c-13](R09c.md#r09c-13)
