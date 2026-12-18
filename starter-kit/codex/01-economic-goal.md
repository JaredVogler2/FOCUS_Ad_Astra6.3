# Codex | Can a better next shift reduce fleet penalty?

Use only the synthetic FOCUS checkout. Continue Stage 30. Read AGENTS.md, prompts/README.md, focus-app/docs/execution/{STATUS.json,PROGRESS.md,GOALS.md,DECISIONS.md,SCALE_REPORT.md}, the economic objective, the constraint catalog and applicable corrections. Preserve stage order and existing acceptance gates. Identify the commit, existing tests and current behavior before editing. One integrator owns shared files. No external publication, production access, release changes, unrelated UI work or tuning to specific IDs.

## Deliver one offline comparison and at most one opt-in improvement

1. Reproduce the known counterexample in focus-app/evidence/30/points_next/RESCUE.md and the economic redispatch experiment in focus-app/evidence/30/feasible_next/README.md. From focus-app start with the following commands.

   ```sh
   python -m pytest -q evidence/30/points_next/test_rescue.py
   python -m evidence.30.points_next.rescue > /tmp/focus-rescue.json
   python -m pytest -q tests/integration/test_etrac_through_delivery.py tests/integration/test_etrac_shift_changes.py
   ```

   Label recorded evidence separately from fresh runs. Confirm the validated unrestricted 728-job challenger beats the original two-pass forecast. The original disabled improvement moves and delay repair. The $975,849.27 difference is a reproduction check, never a target for unseen data. Check if current search already closes it.
2. Compare neutral, two-pass, current configured search and one experimental strategy under equal opportunities. Use the same original cut, horizon, resources, commitments and hard checks. Log effort and real timing. Compare fixed move limits for deterministic replay and equal elapsed budgets for operational value. Separate setup, search and validation. Treat timeouts as outcomes. Include smaller exactly enumerable cases where practical.
3. Test ONE change if justified. For example, identify shared inspectors or scarce crews on paths that determine costly late finishes. Propose an alternate order or release of a contested slot, then rebook affected work and evaluate the whole fleet. Start in focus-app/focus/engine/max/optimizer/orchestrator.py. Use normal candidate admission, the canonical comparator and independent FINAL against original inputs. No fabricated holds, changes to actual readiness, relaxed checks, bypassed commitments or answer keys. Retain the validated incumbent when the trial fails. Keep the feature off by default.
4. Assess the next shift separately from unconstrained forecasts. Take each independently valid proposed executable shift and hold its actions fixed. Continue through delivery using the same forecasting policy and available assumptions. Verify each continuation preserves the exact shift, known commitments and global resources. Report whether the cheaper forecast changes which feasible assignments would actually be issued. If the existing interface cannot support that safely, demonstrate the gap with a failing case in an isolated experiment and propose the smallest safe contract. Do not alter acceptance rules.
5. Use unseen seeds and different congestion, absence, kit, QA and repair patterns. Include prior commitments, early kit receipt and undated shortages. Freeze the method before evaluating holdouts. Report worst regressions, unchanged cases, cost by aircraft, global known coverage and absolute cost changes. A cheaper subtotal caused by losing a finish is not a win. No global optimum or realized savings claims.

## Exit criteria

Return a reviewable diff, repeatable command, test output, comparison table and a recommendation to retain, reject or investigate. The goal can succeed even if the experiment loses. Preserve zero violations and zero required skips for every eligible candidate. Keep production defaults unchanged. Flag changes to the specification for owner review. Update repository evidence and stage records per instructions without claiming completion of Stage 30.
