# From_Nothing_Focus_Fable2 — FOCUS + Gridiron rebuild specification

A complete, ordered prompt series and its normative reference documents for building **FOCUS** — a production-grade,
whole-fleet scheduling application and dashboard for aircraft final assembly — **from an empty folder**, with the
**Gridiron** performance league incorporated. Hand this repository to a coding agent that has no other context; it is
the entire specification.

## What gets built

1. **The scheduler.** Every aircraft with open work, through delivery, with named crews, certifications held over the
   whole work interval, pure team/shift pools, per-line calendars and three shifts, typed precedence, rework, parts,
   quality holds, transfer time and the activation cap — minimizing exact late-delivery dollars (the owner's airline
   economic proxy rate × minutes late ÷ 1,440, due at CS744 unload + 2 days), compared lexicographically after
   feasibility and kept commitments. Deterministic and rule-based; independently validated.
2. **The pre-shift pipeline.** Three times a day, ≤ 20 minutes from the data cut to the accepted executable plan and the
   dashboard data that shows it: acquire → admit → schedule → validate → stage → read back → sign → accept → publish,
   then the forecast.
3. **Canonical team-shift scoring.** Each shift against the plan accepted before it started; reviewed excusals; one
   formula (80% output, 20% plan adherence, extra work credited at 80%); rollups for any team, superintendent or period.
4. **Gridiron.** A football-league presentation of the same canonical facts — team cards, policy-gated player cards,
   deterministic weekly games, standings — that never becomes a second score.
5. **Dashboards.** iOS-style and Classic shells over one scoped API; 17 operational views plus supplementary panels.

## How to use this repository

Give it to a coding agent with this instruction:

> Read `AGENTS.md`, then execute `prompts/00_READ_FIRST.md` and every prompt in `prompts/` in order. Do not skip a gate.

## Contents

| Path | What it is |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | The brief the coding agent reads first. |
| [`prompts/`](prompts/README.md) | 32 stage prompts (00–31), each with read-first list, deliverables, normative rules, algorithms, SQL objects, reason codes, named tests, lessons from the first build, an acceptance gate and a hand-off. |
| [`docs/reference/`](docs/reference/00_INDEX.md) | Normative reference: glossary, architecture, policy registry, decisions and lessons, **economic objective**, scheduling constraints, **certification and eligibility**, scoring, data sources, pipeline and operations, UI and API, Gridiron, acceptance catalog (C01–C70, A01–A100+), synthetic fixtures, **scoring policy decision** and **scoring lab testing guide**. |
| [`docs/sql/`](docs/sql/INDEX.md) | **SQL Server data dictionary**: every table and column with type, nullability, keys, constraints, indexes, lifecycle enforcement, writer/reader and retention (generated), plus the hand-written [schema guide](docs/sql/00_SCHEMA_GUIDE.md). |
| [`schema/`](schema/focus_schema.yaml) | The single schema authority (YAML) and the role/grant matrix. |
| [`sql/`](sql/) | Generated DDL, generated lifecycle triggers and grants, hand-written procedures/views, generated reference-data seeds (the owner's rate table) and SQL tests. |
| [`tools/`](tools/) | `schema_tool.py` (validate + generate), `economics_seed.py` (rate-table seed from the owner's CSV) and `verify_sql_server.sh` (install, seed and test on SQL Server 2022). |
| [`fixtures/`](fixtures/) | The owner's rate table ([`airline_economic_proxy.csv`](fixtures/economics/airline_economic_proxy.csv): daily late-delivery cost per operator airline × 787 minor model, 94 rows), the open-order mix, the customer→operator map and reference policy bundles. |

## Verification performed on this specification

- Every generated DDL file, every programmability script and every SQL test is executed on **SQL Server 2022
  (RTM-CU28, Developer)** by `tools/verify_sql_server.sh`; the GitHub Actions workflow
  [`verify-spec`](.github/workflows/verify-spec.yml) repeats this on every push.
- The SQL tests prove the protocol rules inside the database: source runs complete only with their mandatory datasets
  and same-run control-station windows; heads move forward only, by version; staging needs valid FINAL and DETACHED
  validations of exactly the staged bytes; acceptance needs a clean READBACK; the plan head moves last and only when the
  read model matches its manifest; test keys cannot accept live executable plans; history is append-only; each SQL role
  can do exactly its job (positive and negative grant tests executed as role members).
- The owner's rate table is **stored in SQL Server** on every verification run: `sql/seed/01_airline_economic_proxy.sql`
  (generated from the CSV) loads all 94 operator × minor-model rates through `focus.usp_LoadEconomicRateTable`, which
  hashes the exact file bytes; the test proves exact rates per airline and model, unpriced pairs listed (Qatar Airways
  787-10, Turkish Airlines 787-10), immutability and least privilege. Admission refuses to price an aircraft whose rate
  differs from the stored table, so the objective function's rates are provably the owner's file.

## Where it comes from

Written from the first build's specification (`FOCUS_FROM_NOTHING_MASTER.txt`), its decisions register (D-01…D-32,
OD-01…OD-18), decision playbook (DEC-00…DEC-35), explainers, data contracts, SQL migrations and schema ledger,
investigation reports and reviews, the owner's later decisions — including the economic late-delivery penalty
objective — and the Gridiron prototype, then corrected wherever the first build was found wrong. The corrections are
recorded in [`docs/reference/04_DECISIONS_AND_LESSONS.md`](docs/reference/04_DECISIONS_AND_LESSONS.md).

## Regenerating and verifying the schema

```bash
pip install pyyaml
python tools/schema_tool.py check
python tools/schema_tool.py generate
python tools/economics_seed.py          # after any change to fixtures/economics/*.csv
```

```bash
docker run -d --name focus-mssql -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD='<disposable password>' -p 14333:1433 mcr.microsoft.com/mssql/server:2022-latest
```

```bash
SQLCMD="docker exec -i focus-mssql /opt/mssql-tools18/bin/sqlcmd" FOCUS_VERIFY_PASSWORD='<disposable password>' tools/verify_sql_server.sh
```

## Data

Synthetic data only, plus the owner's rate table derived from public data (kept here with the owner's approval).
No company rows, credentials or personal data belong in this repository.
