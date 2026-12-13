# Minor-model dependency templates

A single synthetic cut can contain many aircraft with the same baseline job identifiers. The dependency builder now compiles a common direct precedence list separately for each successor identifier and effective minor model. It stores raw relationship labels, signed lag, hardness, predecessor identifier and evidence ordinal. Every aircraft resolves each endpoint against its own census before the builder emits an edge. The compiled list contains no line numbers, job transport keys, rework records or evidence objects. Its lifetime ends with the successor group.

A missing predecessor, changed model, repeated effective arc, ambiguous endpoint, non-precedence relationship, self-edge, invalid flag, invalid lag or rework relationship sends the affected group through the existing general path. That path retains duplicate resolution, missing-option search and quarantine behavior. Only jobs named as successors require a carrier list. Sorting one line at a time preserves the original order while limiting temporary sort keys to one aircraft.

## Comparison with 7d742ac

The [driver](compare.py) compares the original source from the Git archive with the candidate file. It uses 18 synthetic aircraft, six each of minor models 8, 9 and 10. Each aircraft has 4,500 interwoven baseline jobs and 3,000 line-specific rework jobs. One test retains model-specific shop order identifiers. The other gives corresponding baseline jobs the same identifier across all three models, preserving the model effectivity columns in the source network.

Each test expanded 46,227 input dependencies into 277,362 ordered edges across 135,000 jobs. Every edge and attached evidence record matched, as did the lookup sequence, diagnostics, dispositions, reasons and counts. All direct `FINISH <= START` dependencies remained finish-to-start. Every endpoint was on its own aircraft.

| Identifier scheme | Median CPU before | Median CPU after | Median elapsed before | Median elapsed after |
| --- | ---: | ---: | ---: | ---: |
| Model-specific | 5.062 s | 4.338 s | 5.081 s | 4.355 s |
| Shared across models | 4.271 s | 2.110 s | 4.273 s | 2.112 s |

The [measurements](results.json) include five alternating pairs per case, source hashes, host characteristics and all sample times. The candidate used less CPU in all five shared-identifier pairs and three of five model-specific pairs. Absolute times varied on a shared host. Peak process RSS across both implementations and setup was 311,572 KiB. The 600 MiB process address-space cap remained in force.

Four additional synthetic checks covered missing options, bridges, duplicate hardness, invalid lags, self-edges, unknown models, concurrency, rework and uncarried successors with mandatory advisory handling on and off. Fixture and live mode labels exercised policy branches on the same synthetic records. There was no connection to operational data.

These timings include only template instantiation with prepared source evidence. They exclude acquisition, census construction, rework admission, phase expansion, schedule generation, publication and display.

## Reproduce

Run in `focus-app` with local Git history and the project dependencies.

```bash
PYTHONHASHSEED=42 nice -n 19 .venv/bin/python -B evidence/30/template_reuse/compare.py
.venv/bin/python -m pytest -q tests/unit/test_template_reuse.py tests/unit/test_template.py tests/unit/test_bridging.py
```
