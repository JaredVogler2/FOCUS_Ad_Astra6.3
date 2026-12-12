# Differences that change the build — other effects or no operational change (3)

Part of the register in [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md) (section 3). The recommended reading follows the
specification's own order of authority. Full text of each entry (quotes, what depends on it, the reasoning, the
correction) is behind the id. Differences that wait for the owner are in [`OWNER_DECISIONS.md`](OWNER_DECISIONS.md).

| id | difference | A | B | recommended | checked by |
| --- | --- | --- | --- | --- | --- |
| [P25-19](detail/P25.md#p25-19) | Game-engine calibration: pairings are simulated at bucket midpoints, but the target is worded 'underdog wins > 0 at the clamp' | [`prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md:275-280`](../../../../prompts/25_GRIDIRON_SIMULATION_AND_LEAGUE.md#L275) | [`docs/reference/12_GRIDIRON.md:534-535`](../../../../docs/reference/12_GRIDIRON.md#L534) | both readings can stand together once the wording is aligned | final judgment |
| [P28-16](detail/P28.md#p28-16) | 'Governance line' names two texts: the league home's own line (12 §14.1) and the footer of every Gridiron view (12 §14.4, prompt 28 rule 3) | [`docs/reference/12_GRIDIRON.md:686`](../../../../docs/reference/12_GRIDIRON.md#L686) | [`prompts/28_GRIDIRON_UI.md:68-69`](../../../../prompts/28_GRIDIRON_UI.md#L68) | both readings can stand together once the wording is aligned | final judgment |
| [P29-15](detail/P29.md#p29-15) | Stage 29 hands scenario benchmarking at scale to stage 30, but stage 30 has no scenario benchmark | [`prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md:346`](../../../../prompts/29_TWIN_SCENARIOS_EXPLANATIONS.md#L346) | [`prompts/30_SIMULATION_SCALE_PERFORMANCE.md`](../../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md) | reading B (prompts/30_SIMULATION_SCALE_PERFORMANCE.md) | third reading |
