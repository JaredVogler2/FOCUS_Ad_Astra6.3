# Project reports and workbooks

These are dated snapshots of the synthetic development work. Use the linked evidence and [current decisions](../execution/DECISIONS.md) when interpreting earlier assumptions. A test workbook can show example assignments without establishing delivery feasibility for a full production workload.

| Report | What to look for | Supporting work |
| --- | --- | --- |
| [Shift review · Excel](FOCUS-Shift-Review.xlsx) | Two SQL runs, 50 aircraft and one quarter of team grades | [Scheduling receipts](../../evidence/30/repeat_sql/README.md) and [performance reads](../../evidence/30/grade_sql/README.md) |
| [Fleet scale and performance](../../evidence/30/REPORT.md) | Full-density one- and five-aircraft timings and measurement limits | [Three SQL runs](../../evidence/30/pipeline-1/1/python.json) |
| [Simulated team performance](../../evidence/30/simulation/team-performance.png) | Six shifts, twelve plans and 42 evaluations | [Trial and replay checks](../../evidence/30/simulation/trial.json) |
| [Twin, scenarios and explanations](../../evidence/29/REPORT.md) | Shift reconciliation, protected plan and rank evidence | [Trial receipt](../../evidence/29/rehearsal.json) |
| [Optional team league](../../evidence/28/REPORT.md) | Team evidence, privacy checks, revision history and replay | [Browser matrix](../../evidence/28/check_workflows.json) |
| [Operational dashboard verification](../../evidence/27/REPORT.md) | Closed-shift grading, ownership boundaries and workflow tests | [Browser matrix](../../evidence/27/check_workflows.json) |
| [Published fleet and browser](../../evidence/26/fleet/README.md) | Cold and recovery timings, readback and aircraft pricing | [Screens and API checks](../../evidence/26/REPORT.md) |
| [Scheduling plan · PDF](FOCUS-Scheduling-Plan.pdf) | Steps from source reads to a visible shift plan | [Delivery plan](../execution/SCHEDULING_DELIVERY.md) |
| [Synthetic development · PDF](FOCUS-Synthetic-Development.pdf) | How to test before connecting company systems | [Rehearsal guide](../execution/SYNTHETIC_DEVELOPMENT.md) |
| [Production workload · PDF](FOCUS-Production-Workload.pdf) | Four positions, shared job definitions and aircraft-local links | [Network trials](../../evidence/15/volume/REPORT.md) |
| [Work and inspections · PDF](FOCUS-Work-and-Inspection-Check.pdf) | How phases and release conditions relate | [Phase verification](../../evidence/12/REPORT.md) |
| [Crew and costs · PDF](FOCUS-Crew-and-Costs.pdf) | Resource conflicts and delivery economics | [Duty ledger](../../evidence/13/REPORT.md) and [costs](../../evidence/14/REPORT.md) |
| [Airline rates · Excel](FOCUS-Airline-Rates.xlsx) | Customer and minor-model pricing | [D-36 sample sizes and estimates](../../evidence/14/d36/REPORT.md) |
| [Roster and eligibility · Excel](FOCUS-Roster-and-Eligibility.xlsx) | Availability and qualifications | [Roster](../../evidence/07/REPORT.md) and [eligibility](../../evidence/08/REPORT.md) |
| [Assignment trial · Excel](FOCUS-Assignment-Trial.xlsx) | Small crew allocation examples | [Assignment rehearsal](../../evidence/04/ASSIGNMENTS.md) |
| [Fleet schedule · Excel](FOCUS-Fleet-Schedule.xlsx) | 50-aircraft template and sample assignments | [Worker timing and validation](../../evidence/15/REPORT.md) |

The [later four-position trial](../../evidence/16/positions/README.md) used 6,000 jobs, a different workload from the fleet workbook. Newer results are kept as machine-readable receipts with the scripts that generated them.
