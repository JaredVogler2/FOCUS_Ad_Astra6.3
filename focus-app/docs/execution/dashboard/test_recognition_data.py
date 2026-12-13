"""The offline recognition panel must display only the two checked, synthetic samples."""

import json

import pytest

if __package__:
    from . import recognition_data as export
else:
    import recognition_data as export


def test_archive_matches_page():
    export.embed(check=True)
    data = export.archive()
    six, fleet = data["samples"]
    assert [(t["team"], t["xp"], t["awards"]) for t in six["teams"]] == [
        ("PROD-A", "48", 2),
        ("PROD-B", "0.4", 1),
    ]
    assert fleet["teams"][0]["xp"] == "249.6"
    assert fleet["teams"][0]["awards"] == 26
    assert len({r["line"] for r in fleet["events"]}) == 12
    for key in ("EVL-", "UNIT-", "EVT-", "JOB-", "REC-", "BDG-", "PHS-", "PLN-"):
        assert key not in json.dumps(data)


@pytest.mark.parametrize(
    "edit",
    [
        lambda a: a.update(policy="OFFICIAL"),
        lambda a: a.update(subject="forbidden"),
        lambda a: a["samples"][0]["teams"][0].update(team="Outside"),
        lambda a: a["samples"][0]["teams"][0].update(xp="45"),
        lambda a: a["samples"][1]["events"].pop(),
        lambda a: a["samples"][0]["events"][0].update(job="person"),
        lambda a: a["samples"][0]["events"][0]["detail"].update(name="forbidden"),
        lambda a: a["samples"][0]["events"][1].update(xp="1"),
        lambda a: a["samples"][0]["events"][3].update(minutes=3),
        lambda a: a["samples"][0]["events"][3]["detail"].update(factor="1"),
    ],
)
def test_invalid_archives_are_rejected(edit):
    data = export.archive()
    edit(data)
    with pytest.raises(ValueError):
        export.validate(data)
