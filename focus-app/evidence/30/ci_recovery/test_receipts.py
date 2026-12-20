"""Keep hosted startup errors, application regressions and local reruns distinct."""

from pathlib import Path

from focus.codec import strict_loads


def test_local_native_comparisons_and_recorded_install_failure():
    doc = strict_loads(Path(__file__).with_name("local-45e0c5c.json").read_bytes())
    assert doc["synthetic"] is True
    first, *runs = doc["paired"]
    assert first["commit"].startswith("45e0c5c") and first["dirty"] is False
    assert [job["exit"] for job in doc["jobs"]] == [0, 0, 0, 0, 1, 0]
    assert all(j["commit"] == first["commit"] and j["dirty"] is False for j in doc["jobs"])
    failed, fixed = doc["jobs"][-2:]
    assert failed["name"] == fixed["name"] == "native_parity"
    assert failed["script_sha"] == fixed["script_sha"]
    assert len(runs) == 6
    assert {(r["case"], r["purpose"]) for r in runs} == {
        (case, purpose)
        for case in ("demo", "template12", "production1")
        for purpose in ("EXECUTABLE", "FORECAST")
    }
    for r in runs:
        assert r["equal"] is True and r["violations"] == r["required_skips"] == 0
        assert r["moves"] == (20 if r["case"] == "demo" else 0)
        assert len(r["decision_sha"]) == len(r["payload_sha"]) == 64


def test_original_dispatch_regression_retested_by_both_hosted_jobs():
    from collections import Counter

    rows = strict_loads(Path(__file__).with_name("green-063fd09.json").read_bytes())
    expected = {
        "actionlint",
        "schema",
        "schema-and-sql",
        "ui",
        "sql_server",
        "fixture_pipeline",
        "native_parity",
        "unit_integration",
        "lint_imports",
    }
    assert len({r["id"] for r in rows}) == 18
    assert Counter(r["name"] for r in rows) == dict.fromkeys(expected, 2)
    for job in rows:
        assert job["head_sha"] == "063fd091f2557946930a57b7002b94dc9f6f0fb7"
        assert job["status"] == "completed" and job["conclusion"] == "success"
        assert job["html_url"].endswith("/job/" + str(job["id"]))
        assert job["started_at"] <= job["completed_at"]
