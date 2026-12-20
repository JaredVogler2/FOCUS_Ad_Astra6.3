"""A109. Bind the six-team presentation and SQL comparison to current scoring evidence."""

from hashlib import sha256
from importlib import import_module

from focus.codec import content_sha256, strict_loads

game = import_module("evidence.24.game")


def test_grade_replay_matches_archive_and_nine_rating_runs(monkeypatch):
    rate = game.rate_week
    observed = []

    def collect(*args, **kwargs):
        run = rate(*args, **kwargs)
        observed.append(content_sha256(run))
        return run

    monkeypatch.setattr(game, "rate_week", collect)
    assert game.generate() == (game.HERE / "game.json").read_bytes()
    parity = strict_loads((game.HERE / "parity.json").read_bytes())
    assert len(observed) == 9
    assert observed == [run["fixture_sha"] for run in parity["runs"]]
    assert parity["sql_authority_captures"] == 12
    assert [r["identical_full_run"] for r in parity["runs"]] == [True] * 6 + [False] * 3
    store = strict_loads((game.HERE / "store.json").read_bytes())["result"]
    assert store["outputs_sha"] == parity["runs"][0]["sql_sha"] == observed[0]


def test_grade_change_preserves_every_team_quantity_and_only_rebinds_provenance():
    def normalized(folder):
        data = strict_loads((folder / "game.json").read_bytes())
        sources = [
            measure.pop("source_digest_sha")
            for week in data["weeks"]
            for team in week["teams"]
            for measure in team["measures"]
        ]
        return data, sources

    prior = game.HERE / "grading-demo-v1"
    assert (
        sha256((prior / "game.json").read_bytes()).hexdigest()
        == "0637426cba53ae2714f16da71bd57b6eeb16aa3559ee321fce8c84c4164d44a2"
    )
    before, v1 = normalized(prior)
    after, v2 = normalized(game.HERE)
    assert before == after
    assert len(v1) == len(v2) == 270
    assert sum(a != b for a, b in zip(v1, v2, strict=True)) == 268
