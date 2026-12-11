# chunk 18 mentions
1. mopup:SM (seen in passing 1) - vIncumbentAtHead called 'pipeline role only' in prompts/20 l.258, prompts/19 l.160, 03_publication.sql l.247, while roles.yaml l.41 and 90_roles_and_grants.sql l.298/687 grant it to signer and evaluator.
2. mopup:SM (seen in passing 2) - preflight role set in prompt 03 (web|worker|signer|installer, l.59, l.248) differs from FOCUS_ROLE values in 03_POLICY_REGISTRY l.439.
3. clusters:16 - docs/reference/03_POLICY_REGISTRY.md l.191 still says 'not accepted' for the late-risk alert (others say finalized).
4. clusters:22 - 'rates load' invalid input exits 1 (prompts/06 l.73) against the CLI exit map (page 10: invalid input exit 2), not covered by an exception.
5. clusters:01 - deps.policy[...] / policy[...] subscripts at prompt 06 l.160, prompt 07 l.335/337/391/439/441, prompt 08 l.304, prompt 29 l.138, while stage-01 Policy defines no __getitem__ ("needs its own entry").
6. clusters:07 - ROSTER_SITE_MISMATCH (a workforce note in prompt 07 / page 07) is not in the 09 l.920 notes row of the gap catalog.
