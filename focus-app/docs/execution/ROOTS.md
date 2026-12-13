# Roots

Where the application and its specification live, and what they were built against. Written in stage 00; stage 01 adds the
SHA-256 of every file copied from the specification and the locked package versions.

## Current checkout · December 13, 2026

The owner chose [FOCUS Ad Astra 6.3](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3) as the private development repository. Use branch `main`. The repository root is SPEC_ROOT and `focus-app/` is APP_ROOT. The original root README is now [SPECIFICATION.md](../../../SPECIFICATION.md) with its content unchanged. The [repository guide](../../../README.md) points to the current implementation. Keep source specification files separate from the application's working copies. A root GitLab include selects the application jobs. The following paths, origins and initial status metadata document the original build environment.

## Application root (APP_ROOT)

| Item | Value |
| --- | --- |
| Absolute path in the build session of 2026-12-04 | `/home/user/From_Nothing_Focus_Fable2/focus-app` |
| Path relative to the Git repository that carries it | `focus-app/` |
| How code finds it | APP_ROOT is the directory that holds `pyproject.toml`; nothing in the package depends on the absolute path above (it differs on every checkout, CI runner and host) |
| Git repository | `github.com/JaredVogler2/From_Nothing_Focus_Fable2` (private), branch `claude/vigilant-wright-afqh5c` |

**Why the application sits inside the specification repository's working tree** — decision A-01 in
[`DECISIONS.md`](DECISIONS.md). In short: this build session can push to exactly one repository. The application is a
self-contained folder; no file of the specification is edited; the folder can be moved to its own repository (GitHub or
the company GitLab) unchanged, with history, by `git subtree split --prefix=focus-app`.

## Specification root (SPEC_ROOT, read-only)

| Item | Value |
| --- | --- |
| Absolute path in the build session | `/home/user/From_Nothing_Focus_Fable2` |
| Commit | `d6ba4aaa75095ef674f8a3d517666ab5cae02c31` (2026-11-16T01:41:49-05:00) |
| Relative to APP_ROOT | `..` |
| Rule | Read-only. Nothing under `AGENTS.md`, `CLAUDE.md`, `README.md`, `prompts/`, `docs/`, `schema/`, `sql/`, `tools/`, `fixtures/` or `.github/` of the specification is created, edited or deleted by this build. The application owns its own copies from stage 01 on. |

## Verified baseline of the specification (2026-12-04, before any application code)

| Check | Command (run in SPEC_ROOT) | Result |
| --- | --- | --- |
| Schema model | `python tools/schema_tool.py check` | `OK: 186 tables, 2304 columns` |
| Generated files current | `python tools/schema_tool.py generate --check --strict` | clean, exit 0 |
| Economics seed current | `python tools/economics_seed.py --check` | current, exit 0 |
| Full SQL install and tests | `tools/verify_sql_server.sh` on the disposable engine below | every DDL, programmability and seed file applied; test files 01–12 passed; exit 0 |
| Installed inventory | (printed by the script) | `focus`: 105 tables, 19 views, 30 procedures, 50 triggers · `focus_stage`: 24 tables · `gridiron`: 26 tables, 12 views, 9 procedures, 22 triggers · `IE787`: 3 tables · `WEB_APP`: 28 tables |

## Build and verification environment (2026-12-04)

| Item | Value |
| --- | --- |
| Operating system | Ubuntu 24.04.5 LTS, Linux 6.18, x86-64, 4 CPUs, 15 GB memory |
| Interpreter | CPython 3.12.3 (`/usr/bin/python3.12`) — the interpreter the application is developed, locked and tested on (D-15) |
| Disposable SQL Server | SQL Server 2022 `16.0.4325.4` RTM CU28, Developer Edition (64-bit), image `mcr.microsoft.com/mssql/server:2022-latest` (digest `sha256:4525e3efac9f3e241cb003bb2ff2a82818b502f37e12049d788b1a9fa7e13b7f`), container `focus-mssql`, port 14333, throw-away `sa` password, no company data |
| SQL client tools | Microsoft ODBC Driver 18 for SQL Server; `sqlcmd` and `bcp` from mssql-tools18 |
| Other toolchains present | Rust (cargo/rustc) 1.97, Node 22, gcc 13, uv 0.11, Chromium with Playwright |

The disposable engine holds synthetic rows only. It is dropped and recreated by `tools/verify_sql_server.sh`; it is never a
shared or production server. Nothing in this build has been installed, signed, accepted, deployed or run against a company
system (`live_verified` is false everywhere).

## Application build on 2026-12-12

This checkout uses `/workspace/scratch/focus/focus-app` on `build/python-foundation`. The original path in the register is historical.
The installed interpreter is CPython 3.12.14 on Linux x86-64. From the application directory, install
`python -m pip install -e ".[verify,dev,producer]"` and record `python -m pip freeze --exclude-editable > requirements.lock`.
The [lock](../../requirements.lock) covers runtime, verification, development and the optional Teradata producer.
The default CI install omits the producer. Neither the optional ODBC nor solver extra is in this environment.

```text
blinker==1.9.0
click==8.5.1
Flask==3.1.3
greenlet==3.5.6
iniconfig==2.3.1
itsdangerous==2.2.0
Jinja2==3.1.6
MarkupSafe==3.0.4
packaging==26.4
playwright==1.66.0
pluggy==1.7.0
pycryptodome==4.7.0
Pygments==2.21.0
pymssql==2.4.7
pytest==9.2.0
PyYAML==6.0.4
ruff==0.17.7
teradatasql==20.0.0.76
tzdata==2026.6
waitress==3.0.2
Werkzeug==3.1.9
```

## Files copied from the specification

All 86 files below matched the bytes at `d6ba4aaa75095ef674f8a3d517666ab5cae02c31` during setup.
Paths are relative to the application directory. Hashes describe the initial copies.

| File | SHA-256 |
| --- | --- |
| `docs/reference/03_POLICY_REGISTRY.md` | `b31de698e773df83197ad16b5c6ec59b45ee37c6abd267013deffae3492c3b67` |
| `docs/sql/00_SCHEMA_GUIDE.md` | `334f1251c45dd5b530258355a4e4daa98acd11c0d6e8d4097a1aaec2d0e874ab` |
| `docs/sql/01_source_web_app.md` | `793e521b6616bae355c95bec8189f0f48232553353c92f70eb4fcee0675322b9` |
| `docs/sql/02_landing_supplemental_feeds.md` | `3dd39596fda723011a21dfba3d2d832f0a3a50870b353e745d842c26fe3c0508` |
| `docs/sql/03_focus_control.md` | `f3b55e73656b3d0c24259f0a85b76921e226edd1fbed3775c24c7a0a836b331f` |
| `docs/sql/04_focus_source_runs.md` | `781ac6fc41450c46f83328bfd989879f5a33ecfee28f7f443e2d3431e62c4af7` |
| `docs/sql/05_focus_snapshot_work.md` | `8cf933ed4eb234033e24565460a612a40bfabfc340b6645af95bf9a5c96f1616` |
| `docs/sql/06_focus_snapshot_workforce.md` | `d64efcf60c95b7739ed9bd2257304ffb20c68304fa8c156c3e56fd1a18851417` |
| `docs/sql/07_focus_snapshot_economics.md` | `1ee7b1d336353cf1033b06db25af8879748d9cadcf5033b0a20a53b31e1c621e` |
| `docs/sql/08_focus_planning.md` | `2bc6da54186c499a4f6e0ad2fd56f6a585fbb770c26f976e5f3ea44196c6a53b` |
| `docs/sql/09_focus_publication.md` | `17a5af05b48c329ec36620c8b7871b2ed545edeff72cb0105102fcd97147177f` |
| `docs/sql/10_focus_commitments.md` | `46e83ec3c44972e9a050b1bdace79e106aa473010a2a380852be1b3c3112c07f` |
| `docs/sql/11_focus_observations.md` | `3160e2105907081d1003cffcb01010d54e259fba9a06cee0ce8236b53d690340` |
| `docs/sql/12_focus_performance.md` | `110b3caa168c02678ab2099bf3528ad434f5000db10260f7e5e10e71544e6771` |
| `docs/sql/13_focus_analytics.md` | `ad41fff7ac59fc278fecad701a399e61e405e304fc8a790ce474bb66e8d93843` |
| `docs/sql/14_gridiron.md` | `455fe9c9474e013809edac47ed13581e5f411b15a977a6e5903979fc07d18358` |
| `docs/sql/INDEX.md` | `1d13db316fea732d182f37d05b0aa2aeb60be8ccc17f0c3008e5ca2bfd16146f` |
| `fixtures/economics/README.md` | `a77c5e8c424e7ef9b15075f24ebd51ca6071844d8a1fa32fafa7284c04443bd4` |
| `fixtures/economics/airline_economic_proxy.csv` | `1219fa1eeb7819253a9a0ed2392fccf9cb8f4c902311b33f2fb84b2ff8763e8f` |
| `fixtures/economics/customer_operator_map.csv` | `05466b7da65c335afc386c8833fe008809a6ede1d7cc4ce197d2a830a336add9` |
| `fixtures/economics/ticket_revenue_proxy.csv` | `397b9b68dfb4e35a9854eecee9b54ab4c6906cea4ef5e2051f487e4ce7f6a16c` |
| `fixtures/policies/grading-demo-v1.json` | `ca1008de73f3da1207132fb614a8d537afe04632bf1cdc865a88ac5cc1d3f414` |
| `fixtures/policies/gridiron-v1.json` | `3694a53b8d34320d3ad2747f9d857ae2eb9c6f111febd9f060322b6f0e5b1d3e` |
| `fixtures/policies/rebuild-v1.json` | `79c65773b70e3b81c1d23001856ba8a7a35bdadb36fc70984125575f7287cf23` |
| `fixtures/policies/shift-fixture-v1.json` | `847e5ef1965c4d2290729ae8a3922cee6923328da6bf4ad101831113ea3c0af4` |
| `schema/focus_schema.yaml` | `2fa36dfd93a7f10edf43ad66debf01ef14ef3ea3d9980f768b55ce5cd935e1c8` |
| `schema/object_allowlist.json` | `f484d48d7e162151f9d3ef54ae613ae619dbe07b4aa7d50359d90f9464939b62` |
| `schema/roles.yaml` | `7675ab659910216a9f30e9d6766a13a14096237814f567930f81d2bc21b9f9d1` |
| `schema/tables/01_source_web_app.yaml` | `68a8096e2fb7652bcc5e1b275c032a7ad84d1c9107167a760837c412d334ff9f` |
| `schema/tables/02_landing_supplemental_feeds.yaml` | `9cd5ad38588042591ee7fc493d1ea4204f9b6fbddfdc851f170d7915abf57e3b` |
| `schema/tables/03_focus_control.yaml` | `327d8dfa4b446dcc0c87034e3dfa7e4adc7b2fd430ab4123b5e805812ea2fb09` |
| `schema/tables/04_focus_source_runs.yaml` | `b2ae0fb579c0ddd00088553508d54aa3b3940c23d72b86932eafe3e32df4e103` |
| `schema/tables/05_focus_snapshot_work.yaml` | `66d6b38bbd6d192689f179a27957a4df8e6f979a64a641801f8f6a2b0b267b8d` |
| `schema/tables/06_focus_snapshot_workforce.yaml` | `94233c76e24a4992a536bb6b0a9b00f3596279dc34eb1b1afacc368546453b03` |
| `schema/tables/07_focus_snapshot_economics.yaml` | `c1f27c82f011834e55310dcf5d7a77010588b4f12e4815ea78481e6fc3ec3ef9` |
| `schema/tables/08_focus_planning.yaml` | `27ace8eb777b08b233db0b6d758f6f7b48053ae4bff3259e71af0b734933aaa9` |
| `schema/tables/09_focus_publication.yaml` | `37b9d3ed271ad311d12f98e8cf0c51754ddffdd3cfb5bb0e98436a284d8610a7` |
| `schema/tables/10_focus_commitments.yaml` | `d4961bd9347c3354cd0152ab13ec5e6d11462c4a60a517ff01e6294f3ccb9fb3` |
| `schema/tables/11_focus_observations.yaml` | `aa68e46d86e1bb27999f2f1884135c7170a1596f82b5d604f2e358caa373edf2` |
| `schema/tables/12_focus_performance.yaml` | `d1139d75971e1ba88204d6cbdfcf31f96353c2df83c6d079a4a52e92af1d633f` |
| `schema/tables/13_focus_analytics.yaml` | `fb7f98c767835e517c5d60ce404aeb8cb6203e9637b9f070e48ba8a25044f72f` |
| `schema/tables/14_gridiron.yaml` | `f99a159f5f8df38d7acfde4aea82cb61d2182dc979b57a258c75869303639de2` |
| `sql/ddl/01_source_web_app.sql` | `35cde125a2426ae787475d504fdd8225db8e25d6d32768e7e9ff363b424901f0` |
| `sql/ddl/02_landing_supplemental_feeds.sql` | `142d961c2a0300371a1b0ae07b9b80b7934ed1affc3d92d43a05f22268c8366a` |
| `sql/ddl/03_focus_control.sql` | `32acbc2d9b7a341ad5eccfbbd85c0a82794765f4da3e606fa37f14461433a97f` |
| `sql/ddl/04_focus_source_runs.sql` | `c9bd60ffe7b39efed68733feead56ed8cb2440925bbd24cbafda467825a233bb` |
| `sql/ddl/05_focus_snapshot_work.sql` | `5c18461f24ee49bb8d50d14829a90ab909f3a7eb43257283bceca476927f872b` |
| `sql/ddl/06_focus_snapshot_workforce.sql` | `918c3b2ad3c9af3055a1768e976066ffb4a63f35f9fe96c39576179e789adada` |
| `sql/ddl/07_focus_snapshot_economics.sql` | `bdb687e7a0ca606c62669b457621fdab03bf8ae6a41b46b01b726e7d6a37df64` |
| `sql/ddl/08_focus_planning.sql` | `9bd1a5cac7e9156e41efe4660f68ee2fceb9aee6774213a9530f50d7a2357e06` |
| `sql/ddl/09_focus_publication.sql` | `5df558e9b401f1475daae8a4302c0bf004ae8968533a8833c41518386c9fcee4` |
| `sql/ddl/10_focus_commitments.sql` | `1ce1dc8d90c86ec0bb17a096fda82d978dd47f618ad70b8b127f06769411be92` |
| `sql/ddl/11_focus_observations.sql` | `be085cc0a41dc223598a994310d03c8b7420dc0aa99fe97829c084f8a8d71ebb` |
| `sql/ddl/12_focus_performance.sql` | `62271a178cdce63aaa71e9f1849c5e152d5b3f5d0e7d45874f3c8d747717ac69` |
| `sql/ddl/13_focus_analytics.sql` | `e463fe042e748faa0e51922651e5f83c0163055f9dcf9bc6adc67829b349383f` |
| `sql/ddl/14_gridiron.sql` | `3d20cc091ca8951fd1a980d64355063b7be34a7b5664fa30ad76cba9ddd4068d` |
| `sql/ddl/99_deferred_foreign_keys.sql` | `9ad8a8b92c8467c9889b83c226e20939e5c7951ad2bc7549358e914cd949708c` |
| `sql/programmability/01_append_only_triggers.sql` | `fb9a3b870ac7388d8c67269423d3116a9922fd751b9f044380a7297553e9bd57` |
| `sql/programmability/02_source_runs.sql` | `8cce7cb29e9a7958f44d7db84adcf6767e1538d7bcb974054dfb2e28ba44d178` |
| `sql/programmability/03_publication.sql` | `13dbb5c89206db72754d3e431a0725975c2acbcf9e0520d2851805af3be48c9a` |
| `sql/programmability/04_commitments.sql` | `324347f3249d94efb7d194d642cfaa63a06e80abb38e2fefc4963736d55766f8` |
| `sql/programmability/05_observations.sql` | `22442567cabd092d12b17d4201f17cc1b633f81b4527b639af36d3939b84488b` |
| `sql/programmability/06_evaluation.sql` | `37e9b8aec15687f4ae5548e810709df1580f8dc4caa98b581b52d5d4e4b972da` |
| `sql/programmability/07_workforce_eligibility.sql` | `6de219fed3568be4bbeae98aad68f721d87ecd9976ffe987997f4b7c9d1334f7` |
| `sql/programmability/08_gridiron.sql` | `f4ddd116bdbdcbe1bbf92726ebdfcc8102d93698afabcacee9c929c6b9b47848` |
| `sql/programmability/09_retention.sql` | `6a3331288c24be8da4e54e6cf9f316d6a53fa768d9e0516da3f7a96cabe65d33` |
| `sql/programmability/10_analytics.sql` | `04f49055c1cda81c3807aee850f90ae07422e45a300249e25b612b8eeda99c98` |
| `sql/programmability/11_durations.sql` | `530dc84f0c8d0b2e30a68c1fc18e3d33d9af786c39577f81db930791a5f2102e` |
| `sql/programmability/12_economics.sql` | `0798114e03e7cf92e077da85cf24ce5931eee22218c245001667de541c85300f` |
| `sql/programmability/90_roles_and_grants.sql` | `bb5584beca56c834edbc97ef6ac6a4020d3be4f8612a041f7ccb8734a3741340` |
| `sql/seed/01_airline_economic_proxy.sql` | `ea197cb7a30d8cf0dea1925c28873c0adda9fbfff04ff6f23a48636aa5239ed0` |
| `sql/tests/01_source_runs_test.sql` | `dcc26e6725f49829252a3887d8825ed4b8e94ae1115ce2850e8dee85ec3f8925` |
| `sql/tests/02_publication_test.sql` | `15c37b21354735c52513397cf2caf996dc099510d1b47b3b02ec71d23acfcb0f` |
| `sql/tests/03_commitments_outbox_test.sql` | `05e64da2fed41d58d179683d19d67b3085007c5220f3b3e9e3017481843da27b` |
| `sql/tests/04_grants_test.sql` | `1f2526b192e0451b5d117a990b2ea9aeb510dcafc82b486d1ccd1f7f02cde6d8` |
| `sql/tests/05_snapshot_work_test.sql` | `c55dab3e74e63a12126c1371b7ca668b5477ebee9d61417e6f4fe2e0fbf88116` |
| `sql/tests/06_snapshot_work_milestones_test.sql` | `d161eeacebe219f7fbdce5f159cda2e2ac2a36dbf46c68931f45ad9df1bf8e55` |
| `sql/tests/07_eligibility_test.sql` | `b4fba7dfde0dcb06c6bcca70e1a60df5b40ac2119be51d35afc768e79aa9b072` |
| `sql/tests/08_landing_economics_test.sql` | `b3c7522415277e12d19a48fa5495e346f3af909bfe768fcc691cb577060fd745` |
| `sql/tests/09_observations_scoring_test.sql` | `58899597ab2ead5b336626d8cabf744ba31fc3a275508db713bf39b8af841a73` |
| `sql/tests/10_gridiron_test.sql` | `2074a33a068226929af907f837ae7412000c09ce5a4a34fb70467cd75e34e647` |
| `sql/tests/11_duration_parity_test.sql` | `df38cdb62c5241618d12056d133d4f4d2200ae3de923354244cc75a82c072e28` |
| `sql/tests/12_economics_rate_table_test.sql` | `71ccffc3696828fe4c97c3c124a25db83cb179e2c96d710ad8a48ec2d94a66b3` |
| `tools/economics_seed.py` | `421258fb11954219cdb8c8536d1e9350e8f4c954afdb0b92c2677922cacc87cd` |
| `tools/schema_tool.py` | `9da1c106eeefc4743709eb2bf25485993093d4a785c223553b1b502bbef64e86` |
| `tools/verify_sql_server.sh` | `7ad27389e1ea000f09f650dcbc6f4ad749598a0df827d2447e16089c6f2cbcd4` |
