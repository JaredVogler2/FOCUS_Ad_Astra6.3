# Reference documents — index

These pages are **normative**. Prompts cite them by section. They were written from the first build's specification
(`FOCUS_FROM_NOTHING_MASTER.txt`), its decisions register, its explainers, its SQL migrations and schema ledger, its
investigation reports and its reviews, the owner's later decisions (D-22 … D-32), and the Gridiron prototype — then
corrected wherever the first build was later found wrong.

| # | Document | What it settles |
| ---: | --- | --- |
| 01 | [Glossary](01_GLOSSARY.md) | Aircraft-manufacturing and FOCUS terms (line, SOI, control station, CS744, NC/PU/CI, buyoff, BEMS, pool, …) |
| 02 | [Architecture](02_ARCHITECTURE.md) | Components, process boundaries, data flow for one shift, what the web reads and never reads |
| 03 | [Policy registry](03_POLICY_REGISTRY.md) | Every constant: key, value, unit, authority label, decision reference |
| 04 | [Decisions and lessons](04_DECISIONS_AND_LESSONS.md) | Owner decisions (D-/OD-/DEC-), open questions, lessons learned, first-build defects to avoid |
| 05 | [Economic objective](05_ECONOMIC_OBJECTIVE.md) | Late-delivery penalty, comparator, steering weights, criticality, objective status |
| 06 | [Scheduling constraints](06_SCHEDULING_CONSTRAINTS.md) | Every constraint group, its source, its rule module and its validator check |
| 07 | [Certification and eligibility](07_CERTIFICATION_AND_ELIGIBILITY.md) | Certs-to-jobs, certs-to-people, eligible people per job, pools, crews, SQL |
| 08 | [Scoring and performance](08_SCORING_AND_PERFORMANCE.md) | Plan of record, credit windows, excusals, the score formula, rollups, job records |
| 09 | [Data sources](09_DATA_SOURCES.md) | Every input dataset and supplemental feed, column by column, with gap codes |
| 10 | [Pipeline and operations](10_PIPELINE_AND_OPERATIONS.md) | Pre-shift pipeline, 20-minute window, workers, CI/CD, deployment, runbooks, monitoring |
| 11 | [UI and API](11_UI_AND_API.md) | Design tokens, iOS/Classic shells, 17 views, API envelope, endpoints, commands |
| 12 | [Gridiron](12_GRIDIRON.md) | The league, canonical evidence, ratings, simulation, cards, governance |
| 13 | [Acceptance catalog](13_ACCEPTANCE_CATALOG.md) | Requirements C01–C70 and acceptance cases A01–A100 and A101+ |
| 14 | [Synthetic fixtures](14_SYNTHETIC_FIXTURES.md) | The manufacturing_demo scenario and scale fleets, exactly |
| 15 | [Scoring policy decision](15_SCORING_POLICY_DECISION.md) | Decision record SP: keep D-27; adopted diagnostics, dependency tiers, guardrail tests and the scoring lab (R-16); proposals SP-B1…SP-B3 for the owner (OD-21) with exact rules, reasoning and adoption steps |
| 16 | [Scoring lab testing guide](16_SCORING_LAB_TESTING_GUIDE.md) | How any scoring method is tested before the owner decides: axioms, floor simulation with team archetypes, best response, real-data retrospective, pilot, statistics, pre-registered decision rules |

SQL Server: [`docs/sql/00_SCHEMA_GUIDE.md`](../sql/00_SCHEMA_GUIDE.md) (conventions, ids, programmability, roles,
retention, install) and the generated data dictionary [`docs/sql/INDEX.md`](../sql/INDEX.md).
