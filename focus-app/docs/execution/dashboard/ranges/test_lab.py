"""Independent hand totals, range coverage, permissions, revisions and page tests."""

import sqlite3
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from fixture import DDL, START, build
from lab import PAGE, Selection, connection, misses, summary, windows
from reference import reconcile


class HandTotals(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(DDL)
        self.db.execute("INSERT INTO state VALUES(2,'2021-01-01','2021-01-02')")
        self.db.executemany("INSERT INTO grants VALUES('owner','A',?)", [("X",), ("Y",)])
        self.db.executemany(
            "INSERT INTO obligations VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (1, 1, "2021-01-01", 3, "A", "X", 0, "P1", 350, 50),
                (2, 2, "2021-01-02", 1, "A", "Y", 1, "P1", 100, 0),
            ],
        )
        # X was initially recorded as completing 50, corrected to 200.
        self.db.executemany(
            "INSERT INTO summary VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                (1, 1, 50, 0, 0, 0, 350, 0, 0, 0, 0, 0),
                (1, 2, 200, 0, 0, 0, 150, 50, 0, 0, 0, 0),
                (2, 1, 100, 0, 0, 0, 0, 0, 0, 0, 0, 0),
            ],
        )
        self.db.commit()
        self.q = Selection("A", START, START + timedelta(days=1))

    def test_pool_minutes_before_division(self):
        out = summary(self.db, "owner", self.q)
        row = out["policies"][0]
        self.assertEqual(out["verified_fraction"], [3, 5])
        self.assertEqual((row["shifts"], row["corrected_slices"]), (2, 1))
        self.assertEqual(
            (row["frozen"], row["approved_added"], row["verified_observed"]), (450, 50, 300)
        )
        self.assertEqual(row["observed_miss_by_primary_cause"]["parts_or_kit"], 150)
        self.assertEqual(row["observed_miss_by_primary_cause"]["predecessor"], 50)
        first = summary(self.db, "owner", replace(self.q, last=START, shift=3))
        self.assertEqual(first["verified_fraction"], [1, 2])

    def test_missing_summary_keeps_frozen_denominator(self):
        self.db.execute("DELETE FROM summary WHERE id=2")
        self.db.commit()
        row = summary(self.db, "owner", self.q)["policies"][0]
        self.assertEqual(row["planned"], 500)
        self.assertEqual(row["unresolved"], 100)
        self.assertIsNone(row["verified_fraction"])
        self.assertEqual(row["complete_slices_only"]["fraction"], [1, 2])
        absent = summary(self.db, "owner", replace(self.q, team="Y"))["policies"][0]
        self.assertIsNone(absent["verified_observed"])
        self.assertIsNone(absent["observed_miss_by_primary_cause"])
        self.assertIsNone(absent["complete_slices_only"]["fraction"])

    def test_policy_split_has_no_joint_fraction(self):
        self.db.execute("UPDATE obligations SET policy='P2' WHERE id=2")
        self.db.commit()
        result = summary(self.db, "owner", self.q)
        self.assertEqual(result["status"], "MIXED_POLICY")
        self.assertIsNone(result["verified_fraction"])
        self.assertEqual([p["verified_fraction"] for p in result["policies"]], [[1, 2], [1, 1]])

    def test_bad_components_fail_closed(self):
        self.db.execute("UPDATE summary SET verified=201 WHERE id=1 AND revision=2")
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "UNRECONCILED"):
            summary(self.db, "owner", self.q)


class IndexedRanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        file = Path(cls.tmp.name) / "history.db"
        cls.writer = connection(file, reader=False)
        cls.addClassCleanup(cls.writer.close)
        build(cls.writer, days=410, teams=4, jobs=11000)
        cls.db = connection(file)
        cls.addClassCleanup(cls.db.close)
        cls.q = Selection("A", START, START + timedelta(days=409))
        cls.secret = b"disposable-test-secret"

    def test_arbitrary_inclusive_windows_match_frozen_and_raw_records(self):
        for count in (1, 7, 91, 400, 401, 410):
            q = replace(self.q, last=START + timedelta(days=count - 1))
            periods = list(windows(q.first, q.last))
            self.assertEqual(sum((b - a).days + 1 for a, b in periods), count)
            self.assertTrue(all(a <= b and (b - a).days < 400 for a, b in periods))
            output = summary(self.db, "director-A", q)
            self.assertEqual(output["windows"], 1 + (count - 1) // 400)
            self.assertGreater(reconcile(self.db, q, output), 0)
        row = output["policies"][0]
        self.assertGreater(row["pending_units"], 0)
        self.assertGreater(row["unknown_units"], 0)
        self.assertGreater(row["observed_miss_by_primary_cause"]["no_reason"], 0)

    def test_split_positions_and_unassigned_reconcile(self):
        all_work = summary(self.db, "director-A", self.q)["policies"][0]
        rows = [
            summary(self.db, "director-A", replace(self.q, position=p))["policies"][0]
            for p in (-1, 0, 1)
        ]
        for key in ("planned", "verified_observed", "unresolved", "slices"):
            self.assertEqual(sum(r[key] for r in rows), all_work[key])
        self.assertGreater(all_work["slices"], all_work["shifts"])
        self.assertGreater(rows[0]["planned"], 0)

    def test_scope_is_exact_and_parent_never_partial(self):
        own = replace(self.q, team="T00")
        self.assertEqual(summary(self.db, "manager-A", own), summary(self.db, "director-A", own))
        for subject, q in (
            ("manager-A", self.q),
            ("manager-A", replace(own, team="T01")),
            ("manager-A", replace(own, team="T00 ")),
            ("manager-A", replace(own, team="T%")),
            ("manager-A", replace(own, building="a")),
            ("manager-A ", own),
            ("Manager-A", own),
            ("manager-A", replace(own, building="B")),
            ("director-B", self.q),
            ("manager-A", replace(own, team="T00' OR 1=1 --")),
        ):
            with self.assertRaises(PermissionError):
                summary(self.db, subject, q)
            with self.assertRaises(PermissionError):
                misses(self.db, subject, q, self.secret)
        with self.assertRaises(sqlite3.OperationalError):
            self.db.execute("DELETE FROM obligations")
        self.db.rollback()

    def test_cursor_complete_and_bound(self):
        q = replace(self.q, team="T00")
        cursor = None
        seen = []
        expired = set()
        while True:
            page = misses(self.db, "manager-A", q, self.secret, cursor=cursor)
            self.assertLessEqual(len(page["rows"]), PAGE)
            seen.extend(row["job"] for row in page["rows"])
            expired.update(row["evidence"] for row in page["rows"])
            cursor = page["next"]
            if not cursor:
                break
        self.assertEqual(expired, {"IN_WINDOW", "DETAILS_EXPIRED"})
        self.assertEqual(len(seen), len(set(seen)))
        expected = self.db.execute("""SELECT j.job FROM obligations o JOIN outcomes j ON o.id=j.id
            WHERE j.status='MISSED' AND o.team='T00'
            AND j.revision=(SELECT MAX(revision) FROM outcomes x WHERE x.id=o.id)
            ORDER BY o.day,o.id,j.job""")
        self.assertEqual(seen, [r[0] for r in expected])
        token = misses(self.db, "manager-A", q, self.secret)["next"]
        for subject, selection, key, cause, provided in (
            ("director-A", q, self.secret, None, token),
            ("manager-A", q, b"different", None, token),
            ("manager-A", q, self.secret, None, token + "1"),
            ("manager-A", q, self.secret, "tooling", token),
            ("manager-A", replace(q, shift=1), self.secret, None, token),
        ):
            with self.assertRaisesRegex(ValueError, "CURSOR"):
                misses(self.db, subject, selection, key, cursor=provided, cause=cause)

    def test_drift_and_cancellation_do_not_return_partial_period(self):
        before = misses(self.db, "director-A", self.q, self.secret)

        def change(n, day):
            if n == 1:
                with self.writer:
                    self.writer.execute("UPDATE state SET revision=revision+1")
            return True

        with self.assertRaisesRegex(ValueError, "REVISION_DRIFT"):
            summary(self.db, "director-A", self.q, progress=change)
        with self.assertRaisesRegex(ValueError, "CURSOR"):
            misses(self.db, "director-A", self.q, self.secret, cursor=before["next"])
        with self.assertRaises(InterruptedError):
            summary(self.db, "director-A", self.q, progress=lambda n, day: False)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(summary(self.db, "director-A", self.q)["windows"], 2)

    def test_summary_does_not_read_inventory_or_jobs(self):
        queries = []
        self.db.set_trace_callback(queries.append)
        try:
            result = summary(self.db, "director-A", self.q)
        finally:
            self.db.set_trace_callback(None)
        self.assertEqual(result["windows"], 2)
        for sql in queries:
            self.assertNotIn("inventory", sql.lower())
            self.assertNotIn("outcomes", sql.lower())

    def test_effective_transfer_does_not_rewrite_prior_ownership(self):
        path = Path(self.tmp.name) / "transfer.db"
        writer = connection(path, reader=False)
        self.addCleanup(writer.close)
        build(writer, days=1096, teams=21, jobs=70000)
        reader = connection(path)
        self.addCleanup(reader.close)
        query = Selection("A", START + timedelta(days=1094), START + timedelta(days=1095), team="T20")
        for building in ("A", "B"):
            selected = replace(query, building=building)
            out = summary(reader, "manager-moved", selected)
            self.assertEqual(out["policies"][0]["shifts"], 3)
            reconcile(reader, selected, out)
        with self.assertRaises(PermissionError):
            summary(reader, "director-A", replace(query, building="B"))

    def test_invalid_dates_are_not_truncated(self):
        for query in (
            replace(self.q, last=START - timedelta(days=1)),
            replace(self.q, first=START - timedelta(days=1)),
            replace(self.q, shift=True),
        ):
            with self.assertRaises(ValueError):
                summary(self.db, "director-A", query)


if __name__ == "__main__":
    unittest.main()
