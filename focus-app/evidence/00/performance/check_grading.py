"""Stage 00 arithmetic and observation counterexamples only. No score engine or live data."""
from datetime import date
from decimal import Decimal
from fractions import Fraction
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
policy = json.loads((ROOT / "fixtures/policies/grading-demo-v1.json").read_text())["values"]
assert policy["score.policy_status"]["value"] == "DEMONSTRATION"
assert Decimal(policy["score.attainment_weight"]["value"]) == Decimal(".80")
assert Decimal(policy["score.adherence_weight"]["value"]) == Decimal(".20")
assert policy["performance.rollup_max_custom_days"]["value"] == 400
assert policy["performance.evidence_retention_days"]["value"] == 90

# No extra output or sequence charge. Both terms in D-27 equal verified planned / expected.
before = Decimal(100 * 540) / (600 + 60)
after = Decimal(100 * 540) / (600 + 60 - 120)
assert before.quantize(Decimal("0.1")) == Decimal("81.8") and after == 100
assert Fraction(200 + 100, 400 + 100) == Fraction(60, 100)
assert (Fraction(200, 400) + Fraction(100, 100)) / 2 == Fraction(75, 100)
print("Demonstration, pending vs approved relief: 81.8 and 100.0. Pooled: 60, mean: 75.")

# Both changes occurred between equal snapshots. History contains two transitions.
events = [(9 * 60 + 2, "hold"), (9 * 60 + 17, "released")]
assert events[1][0] - events[0][0] == 15
assert not any(events[0][0] <= poll < events[1][0] for poll in (9 * 60, 9 * 60 + 20))
assert (date(2026, 10, 1) - date(2026, 7, 1)).days == 92 > 90
print("A 15-minute hold is invisible at 09:00 and 09:20. Q3 2026 spans 92 days.")
