"""Only frozen six-team diagnostics may enter the offline optional league."""

import json

import pytest

if __package__:
    from . import game_data as export
else:
    import game_data as export


def test_matches_archived_team_demo():
    export.embed(check=True)
    data = export.archive()
    serialized = json.dumps(data)
    assert not any(key in serialized for key in ("PER-", "GPL-", "token", "player", "person", "crew"))
    assert data["authority"] == "GAME_ONLY" and data["official_employment_grade"] is False
    weeks = data["weeks"]
    assert [(w["week"], w["revision"]) for w in weeks] == [(i, 1) for i in range(1, 9)] + [(8, 2)]
    assert all(len(w["teams"]) == 6 for w in weeks)
    assert weeks[3]["teams"]["TRQ"]["status"] == "NEUTRAL"
    assert weeks[5]["teams"]["VLT"]["overall"] is None
    assert weeks[6]["teams"]["STL"]["checks"]["R1"] is False
    before, after = (w["teams"]["RIV"] for w in weeks[-2:])
    assert (before["components"]["Cp"], after["components"]["Cp"]) == (29790, 29850)
    assert (before["overall"], after["overall"]) == ("98.2", "98.3")
    assert (
        before["measures"]["FIRST_PASS_QUALITY"]["base"],
        after["measures"]["FIRST_PASS_QUALITY"]["base"],
    ) == (139, 140)
    assert (
        before["measures"]["PLAN_ADHERENCE"]["digest"] != after["measures"]["PLAN_ADHERENCE"]["digest"]
    )


@pytest.mark.parametrize(
    "edit",
    [
        lambda a: a.update(official_employment_grade=True),
        lambda a: a.update(league_mode="LIVE_TEAM"),
        lambda a: a["weeks"].pop(),
        lambda a: a["weeks"][2].update(week=4),
        lambda a: a["weeks"][0].update(person="forbidden"),
        lambda a: a["weeks"][0]["feeds"][0].update(code="CREW_MEMBERSHIP"),
        lambda a: a["weeks"][0]["teams"][0].update(name="Unknown"),
        lambda a: a["weeks"][0]["teams"][0].update(player="forbidden"),
        lambda a: a["weeks"][0]["teams"][0]["measures"][0].update(source_digest_sha="forbidden"),
        lambda a: a["weeks"][0]["teams"][0]["checks"][0].update(player_id="forbidden"),
        lambda a: a["weeks"][0]["teams"][0]["measures"][0]["raw"].update(den=0),
        lambda a: a["weeks"][3]["teams"][3].update(overall="0.0"),
        lambda a: a["weeks"][5]["teams"][4].update(overall="0.0"),
        lambda a: a["weeks"][6]["teams"][2]["checks"][0].update(passed=True),
        lambda a: a["weeks"][-1]["teams"][1]["components"]["B0"].update(num=111),
        lambda a: a["weeks"][-1]["teams"][1]["components"]["Cp"].update(num=111),
    ],
)
def test_reject_wrong_scope_personal_or_incomplete_evidence(edit):
    source = json.loads(export.ARCHIVE.read_text())
    edit(source)
    with pytest.raises(ValueError):
        export.project(source)
