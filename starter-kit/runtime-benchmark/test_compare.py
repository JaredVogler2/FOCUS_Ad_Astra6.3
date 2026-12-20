import copy
import unittest

from compare import compare

DIGEST = "a" * 64


def study():
    seq = iter(range(20))

    def run(arm, seconds):
        ep = {"elapsed_us": seconds * 1_000_000, "by_shift": True, "navigation_us": 1000}
        search = {"repeatable": True, "stop_reason": "MOVE_LIMIT"}
        return {
            "verified_input": DIGEST, "environment": DIGEST,
            "timeline": {
                "status": "synthetic", "producer": "seeded SQL replica", "dirty": False,
                "observer_sha": DIGEST, "receipt_sha": f"{next(seq):064x}",
                "arm": arm, "revision": ("a" if arm == "control" else "b") * 40,
                "hardware": {}, "options": {}, "policy_ids": [], "seed": 42,
                "samples": [{
                    "cache": "cold", "fleet_counts": {"aircraft": 50, "open_jobs": 135000},
                    "recovered": False, "warnings": [], "decision_sha": DIGEST,
                    "projection_state": dict.fromkeys(("EXECUTABLE", "FORECAST"), "READ_MODEL_VERIFIED"),
                    "search": dict.fromkeys(("EXECUTABLE", "FORECAST"), search),
                    "lead": dict(ep), "manager": {**ep, "elapsed_us": ep["elapsed_us"] + 80_000_000},
                }],
            },
        }

    return {
        "jobs": 135000, "cache": "cold",
        "noise": [{"control": run("control",950), "other": run("control",other),
                   "order": ["control", "control"]} for other in (945,956,950)],
        "pairs": [{"control": run("control",950), "other": run("candidate",other),
                   "order": ["control", "candidate"][::direction]}
                  for direction,other in ((1,880),(-1,875),(-1,882),(1,879))],
    }


class ComparisonTests(unittest.TestCase):
    def test_compares_but_reports_lead_and_manager_separately(self):
        rows = compare(study())["results"]
        self.assertTrue(rows["lead"]["beyond_observed_jitter"])
        self.assertTrue(rows["lead"]["all_candidate_within_900s_and_by_shift"])
        self.assertFalse(rows["manager"]["all_candidate_within_900s_and_by_shift"])
        self.assertEqual(rows["lead"]["max_observed_control_jitter_us"], 6_000_000)

    def test_rejects_changed_input(self):
        s = study()
        s["pairs"][0]["other"]["verified_input"] = "e" * 64
        with self.assertRaisesRegex(ValueError, "input"):
            compare(s)

    def test_rejects_duplicate_receipt(self):
        s = study()
        s["noise"][0]["other"] = copy.deepcopy(s["noise"][0]["control"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            compare(s)

    def test_rejects_deadline(self):
        s = study()
        s["pairs"][0]["other"]["timeline"]["samples"][0]["search"]["EXECUTABLE"]["stop_reason"] = "DEADLINE"
        with self.assertRaisesRegex(ValueError, "nonrepeatable"):
            compare(s)

    def test_rejects_missing_display(self):
        s = study()
        s["pairs"][0]["other"]["timeline"]["samples"][0]["lead"]["navigation_us"] = None
        with self.assertRaisesRegex(ValueError, "authenticated browser"):
            compare(s)

    def test_rejects_unbalanced_order(self):
        s = study()
        for pair in s["pairs"]:
            pair["order"] = ["control", "candidate"]
        with self.assertRaisesRegex(ValueError, "counterbalance"):
            compare(s)
