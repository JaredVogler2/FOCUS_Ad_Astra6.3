"""Current timestamps make this a high-change synthetic exchange."""

from importlib import import_module

study = import_module("evidence.30.verified_refresh.study")


def test_authenticated_export_matches_independent_census_with_and_without_delta(tmp_path):
    samples = []
    for delta in (False, True):
        folder = tmp_path / str(delta)
        folder.mkdir()
        result = study.producer(folder, "SITE=DEMO;PROGRAM=787", delta)
        assert result["mode"] == ("changes" if delta else "full")
        assert result["rows"] == 4688
        assert result["wall_ns"] == sum(
            result[k + "_ns"] for k in ["extract", "confirm", "refresh", "export"]
        )
        samples.append(result)
    direct, delta = samples
    assert (
        delta["content_sha"]
        == direct["content_sha"]
        == "30afb863595254acc976f1b3271f008cc56863ada1d5bbd2b29f4f46581cef8d"
    )
    assert direct["bytes"] == delta["full_bytes"] == 2099120 < delta["bytes"] == 2711344
    assert (tmp_path / "True/result").read_bytes() == (tmp_path / "False/result").read_bytes()
