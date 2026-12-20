# Using Crew with a GovCloud profile

**Work account · Check your profile first.** GovCloud describes the AWS environment for your Kiro Enterprise profile. LTS means Long-Term Support. Crew LTS uses its own release channel and requires an Enterprise Management profile in US East (N. Virginia) or Europe (Frankfurt). Neither is a GovCloud region.

## 01   Prepare the workspace

1. Keep your employer's approved installation. Use the organization's GovCloud sign-in and verify the active work profile and model provider through the approved setup. If unsure, check with IT before opening internal files. Do not install LTS or switch regions for this exercise.
2. Use a clean, approved synthetic checkout. Open the folder containing `AGENTS.md`, `starter-kit/` and `focus-app/`. The 135,000-job benchmark tools are on [draft PR #1](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/pull/1), branch `codex/focus-fleet-benchmarks`. The [homepage](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3#codex-and-kiro-handoff) links to the results. Check the revision before assuming the tools are installed.
3. Click **+** for a new chat, then **Browse** for the project if those controls are available. Select an approved model explicitly. GovCloud profiles do not offer Auto. Choose **Temporary** memory if available, keep **Autopilot off** and use **Normal** or **Interactive** approvals. This exercise needs no Conductor mode.

## 02   Limit the tools before delegating

Open **Customize › Agents › Create** if available. Name the agent `focus-review`. Use an approved model such as Claude Opus 5.5 if listed. Allow file reading, text search and the approved Crew tools for starting and monitoring subagents. Select this agent in the chat. Keep shell, file writes, browser, messaging, schedules and database tools unavailable for this review.

Check **Customize › MCP Servers** or, on older versions, **Agent Capabilities › Integrations (MCP)**. Keep database connections out of this workspace. Retain Crew's own delegation tools. Subagents inherit the session's approval mode. Inspect the actual permissions because a prompt alone cannot restrict access.

## 03   Paste this check before the assignment

```text
Read only the FOCUS project selected for this chat. Identify the project by its root files. Confirm that you can read AGENTS.md, the README, starter-kit/kiro/03-crew-tests.md and focus-app/tests/ui/check_workflows.py. Tell me whether you can start and monitor subagents. Do not run commands, change files, access databases or send messages. Stop after this check.
```

If the checkout or permissions are wrong, correct the project selection. If delegation is unavailable, use separate restricted chats for the three assignments on the next page. Do not broaden permissions to get past a policy restriction.

[GovCloud sign-in](https://kiro.dev/docs/getting-started/authentication/#aws-govcloud-us-regions) · [GovCloud models](https://kiro.dev/docs/models/govcloud/) · [LTS scope](https://kiro.dev/docs/crew/lts/) · [Agents](https://kiro.dev/docs/crew/capabilities/agents/) · [Sessions](https://kiro.dev/docs/crew/chat/sessions/) · [MCP settings](https://kiro.dev/docs/crew/capabilities/mcp-tools/)

---

# Give Crew a real FOCUS problem

**Work account · Three reviewers, one decision.** Ask in the same chat. Where enabled, Crew can create short-lived subagents on demand. There is no special slash command to learn for this step.

## 01   Paste this assignment into Crew

```text
Use up to three parallel subagents to review this synthetic FOCUS checkout. Give each the root location, these restrictions and its own assignment. Read files only. No commands, edits, external calls, real data, messages, commits or deployment. If a worker cannot comply, report the gap.

A. Browser reliability. Trace tests/ui/test_views.py, tests/ui/check_workflows.py, tests/ui/audit.js and focus/web/static/js/views/rollups.js under focus-app/. The manager at 1280 px and lead-prod-a at 390 px once showed different facts in Classic and iOS. Design a delayed-response test for performance/jobs. Explain how to verify fast summary display and eventual equality of complete rows. Cover stale, failed and forbidden responses.

B. Manager experience. Trace focus-app/focus/web/static/js/views/management.js. Identify which calls delay the fleet table. Propose a first screen that makes late aircraft, unknown finishes and conditional forecasts easy to distinguish. Preserve money permissions and visible warnings. Specify an out-of-order response test and a test for changing roles mid-load.

C. Lead experience. Trace the Team Lead board from assignment through the dispatch check. Find where a lead could confuse scheduled work with permission to start. Propose one clearer action for a held job, including reason, owner if known and next step. Include mobile, keyboard and missing-evidence checks.

Return one ranked list with a file and symbol, user impact, evidence, smallest change, proposed test and acceptance criterion for each item. Separate code observations from hypotheses. Do not claim that any tests were run. Select one first change. Stop before editing.
```

## 02   Watch the work and decide

Open **Activity**. Expand a worker to inspect its output. Use **Stop** if it exceeds the assignment. Use **Retry** only after understanding a failure. If no tasks appear, check delegation access and ask which reviewers actually ran. Keep the consolidated report in approved internal storage.

## 03   Ask for the handoff

```text
Turn the first finding into a single reviewable task. Include the exact files allowed to change, a failing control, a passing control, how to verify the UI remains responsive and what would cause rollback. Identify one implementer. Do not implement it.
```

For a second exercise, use [the repository's Crew test brief](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/kiro/03-crew-tests.md) in a separate synthetic test workspace. It covers time of evidence, shared resources, constraints and economic comparisons. Assign disjoint test files and one integrator.

[Subagents and Activity](https://kiro.dev/docs/crew/features/subagents/) · [FOCUS synthetic dashboard setup](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/focus-app/README.md#open-the-dashboard)

---

# Use Kiro IDE and CLI at work

**Work account · Keep company information inside approved systems.** Use independent workspaces for synthetic UI work and internal data discovery. An approved internal runner should handle records. Keep credentials, raw data, private source names, mappings, screenshots and internal results out of personal accounts and public GitHub.

## 01   IDE for a small, testable UI change

Start a Bugfix Spec for the dashboard test. Require the summary to remain usable while job rows load. A fixed delay or a blanket retry can hide the regression. Make the test wait for the expected job state, then compare the actual values and ordering. Keep this change separate from a redesign.

For the next change create **Feature Spec › Requirements-First**. Review requirements, then design, then tasks. Use the [manager rendering brief](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/performance-10x/implementation/11-user-display.md).

```text
Design a FOCUS manager view that shows the complete authorized fleet, cutoff, plan purpose and coverage warnings as soon as the fleet response is verified. Let objective, gaps, capacity and authorized rollup panels settle independently. Prevent stale responses after navigation or publication changes. Check keyboard focus, mobile layout, permission changes and unknown costs. Measure the first complete fleet display and the last panel separately. Return requirements, a design and testable tasks for review.
```

## 02   CLI for repeatable verification

In the synthetic project root with the pinned environment and Chromium installed, start `kiro-cli`. Paste the entire block as a single chat message. If your build lacks `/goal`, send the task as an ordinary prompt. Only one tool edits a given change.

```text
/goal --max 3 Verify the current FOCUS dashboard change using synthetic fixtures only. Report failures, skips and missing coverage. Do not edit, suppress failures, publish or push. Run this command from the focus-app directory.
python -m pytest -q tests/ui/test_views.py::test_browser_matrix tests/ui/test_management_views.py tests/ui/test_early_team_board.py tests/integration/test_plan_views.py
```

## 03   IDE for discovery, CLI for internal replay

Use the [private handoff and owner checklist](../kiro/05-govcloud-handoff.md) to generate the blank mapping worksheet and record evidence for each live gate.

Run [shift discovery](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/kiro/01-discovery.md) and the [Oracle review](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/kiro/04-oracle-technical-review.md) using approved read-only access. Map Oracle and Teradata to the [source contracts](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/docs/reference/09_DATA_SOURCES.md). Verify job identity, effective and recorded times, deletions, reopens, holds, QA and a consistent cutoff. Confirm whether 2,000 per day counts releases, starts or completed jobs after QA.

After review, follow [the internal replay instructions](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/kiro/02-replay.md). Compare one historical cut to an independent census. Keep publication disabled. If history is missing, record the gap and design a prospective capture.

[Requirements-First](https://kiro.dev/docs/specs/feature-specs/requirements-first/) · [CLI chat](https://kiro.dev/docs/cli/chat/) · [Bounded goals](https://kiro.dev/docs/cli/chat/goal/)

---

# Use personal Codex for synthetic trials

**Personal account · Only material authorized for personal use.** Use a separate synthetic checkout and a separate branch for each experiment. Keep work credentials, MCP connections and private context out of personal Codex. Bring reviewed changes into work only through your employer's approved process.

## 01   Start from measured costs

[The PR study](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/351c5420c6a1414498b4117fc3818cef4974035a/focus-app/evidence/30/released_fleet/README.md) covered 135,000 released baseline and rework jobs across 50 aircraft. The default run timed out during forecasting at 900 seconds. A separate limited-search diagnostic took 1,334.182 seconds, excluding publication and display. Input preparation and verification took 644.420 seconds. The forecast first pass took 404.231 seconds within the 489.403-second forecast.

The executable plan kept 92,037 jobs blocked. The conditional forecast placed all jobs. Preserve that distinction. The diagnostic gives a place to start profiling. It cannot serve as a completed default-policy speed comparison.

## 02   Give Codex one experiment

```text
Use the authorized synthetic FOCUS branch with the released-fleet tools. Read AGENTS.md, focus-app/docs/execution/PROGRESS.md and focus-app/evidence/30/released_fleet/README.md. Follow starter-kit/performance-10x/implementation/01-baseline.md. Inspect existing measurements before adding instrumentation.

Profile the repeated projection and manifest work during storage and independent replay. Select one measurable cost. Implement one reversible fixture-only optimization in an isolated branch. Keep the policy, complete horizon, input identity, all validation, rejection of corrupted evidence and exact economics unchanged. Preserve a working control.

Use a small test first, then matched 135,000-job trials under the same settings. Include failures, raw timing and memory. Report solver and display time separately and mark anything unmeasured. Do not merge, deploy or change defaults. Return a reviewable diff and a keep or reject recommendation.
```

## 03   Decide what earns a place in FOCUS

- **Pipeline speed** — Start at the earlier of first pull and cutoff. Stop separately at the lead's verified work and the manager's verified fleet. Include publication. Measure navigation separately. Apply 900 seconds only to a normal pre-shift lead cycle. Measure the initial snapshot, exceptional recovery and delivery forecast separately. Check the 10× goal independently for each display.
- **Operator experience** — Ask a lead to identify the next eligible job and explain a hold. Ask a manager to find the largest known delivery exposure and identify unknowns. Record task time, errors and incorrect decisions on identical scenarios before and after.
- **Scheduler changes** — Require zero violations, zero skipped required checks, protected commitments, unchanged coverage, repeatable decisions and no worse exact penalties. Use five or more alternating matched pairs per primary case, compare against noise and require faster medians plus majority wins. Run heavy timings one at a time.

[Measurement plan](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/performance-10x/implementation/01-baseline.md) · [Speed and replay criteria](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/codex/03-deterministic-replay.md) · [All prompts](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/main/starter-kit/README.md)
