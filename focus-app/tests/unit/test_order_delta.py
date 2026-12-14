"""The offline order producer must match a separately confirmed, complete cut."""

from hashlib import sha256

import pytest

from focus.codec import canonical_bytes
from focus.data.registry import REGISTRY
from focus.data.source_values import canonical_row
from tools.order_delta import rebuild

SCOPE = "SITE=DEMO;PROGRAM=787"
CUT = "2026-10-27T09:40:00Z"


def order(line, soi, status="AVAILABLE"):
    spec = REGISTRY["master_task_list"]
    raw = dict.fromkeys(spec.projection)
    raw.update(
        LINE_NUMBER=line,
        SHOP_ORDER_IDENTIFIER=soi,
        SHOP_ORDER_STATUS=status,
        LOAD_TIMESTAMP="2026-10-26T05:35:00",
        CURRENT_CONTROL_STATION="722",
        MINOR_MODEL_IDENT="9",
        IS_REWORK=False,
    )
    row, issues = canonical_row(spec, raw)
    assert not issues
    return row


def change(before, after):
    item = before or after
    return {
        "op": "INSERT" if before is None else "DELETE" if after is None else "UPDATE",
        "line": item["LINE_NUMBER"],
        "soi": item["SHOP_ORDER_IDENTIFIER"],
        "before_sha": sha256(canonical_bytes(before)).hexdigest() if before else None,
        "row": after,
    }


def ndjson(rows):
    return b"".join(canonical_bytes(row) + b"\n" for row in rows)


def attempt(tmp_path, old, edits, expected, *, mutate=None, **overrides):
    prior, changes, output = (tmp_path / n for n in ("prior", "changes", "out"))
    base, delta, full = map(ndjson, (old, edits, expected))
    if mutate:
        base, delta = mutate(base, delta)
    prior.write_bytes(base)
    changes.write_bytes(delta)
    confirmation = {
        "dataset": "master_task_list",
        "scope": SCOPE,
        "base_cutoff_utc": "2026-10-26T09:40:00Z",
        "cutoff_utc": CUT,
        "base_sha": sha256(base).hexdigest(),
        "changes_sha": sha256(delta).hexdigest(),
        "content_sha": sha256(full).hexdigest(),
        "rows": len(expected),
    }
    confirmation.update(overrides)
    return rebuild(prior, changes, output, scope=SCOPE, cutoff_utc=CUT, confirmation=confirmation)


A, B, C, OTHER = order(1201, "A"), order(1201, "B"), order(1201, "C"), order(1202, "A")
DONE = order(1201, "A", "COMPLETE")


def test_mixed_cut_preserves_same_job_on_another_line_and_original_files(tmp_path):
    prior = [A, C, OTHER]
    edits = [change(A, DONE), change(None, B), change(C, None)]
    expected = [DONE, B, OTHER]
    assert attempt(tmp_path, prior, edits, expected) == {
        "approved_stage_receipt": False,
        "rows": 3,
        "inserted": 1,
        "updated": 1,
        "deleted": 1,
        "content_sha": sha256(ndjson(expected)).hexdigest(),
    }
    for path, rows in (("prior", prior), ("changes", edits), ("out", expected)):
        assert (tmp_path / path).read_bytes() == ndjson(rows)
    with pytest.raises((ValueError, FileExistsError)):
        attempt(tmp_path, prior, [], prior)
    assert (tmp_path / "out").read_bytes() == ndjson(expected)


def test_no_changes_keeps_real_load_clocks_and_uses_sql_text_order(tmp_path):
    # U+0100 begins with a zero byte in UTF-16LE, so it sorts before A.
    rows = [order(1201, "Ā"), A, OTHER]
    assert attempt(tmp_path, rows, [], rows)["rows"] == 3
    assert (tmp_path / "out").read_bytes() == ndjson(rows)


@pytest.mark.parametrize(
    "mismatch",
    [
        {"scope": "other"},
        {"dataset": "pnet_dag"},
        {"rows": True},
        {"rows": 0},
        {"extra": 1},
        {"base_cutoff_utc": "2026-10-28T09:40:00Z"},
        {"cutoff_utc": "2026-10-27T09:39:59Z"},
        *[{field: "0" * 64} for field in ("base_sha", "changes_sha", "content_sha")],
    ],
)
def test_incomplete_or_unbound_evidence_never_publishes(tmp_path, mismatch):
    with pytest.raises(ValueError):
        attempt(tmp_path, [A], [change(A, DONE)], [DONE], **mismatch)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "old, edits, expected",
    [
        ([A, C], [], [DONE, C]),  # missed correction with the same count
        ([A, C], [change(A, DONE)], [DONE]),  # missed removal
        ([A], [change(None, A)], [A]),
        ([A], [change(B, None)], [A]),
        ([B], [change(A, DONE)], [DONE, B]),
        ([A], [change(B, C)], [A, C]),
        ([A], [change(A, OTHER)], [OTHER]),
        ([A], [dict(change(A, DONE), before_sha=sha256(ndjson([A])).hexdigest())], [DONE]),
        ([A], [dict(change(A, None), row=A)], []),
        ([A], [dict(change(None, B), before_sha="0" * 64)], [A, B]),
        ([A], [dict(change(None, B), op="OTHER")], [A, B]),
        ([A], [change(None, B), change(C, None)], [A, B]),
        ([A], [change(None, B), change(None, B)], [A, B]),
        ([A], [change(None, C), change(None, B)], [A, B, C]),
        ([A, A], [], [A, A]),
        ([B, A], [], [B, A]),
        ([dict(A, IS_REWORK=0)], [], [dict(A, IS_REWORK=0)]),
        ([A], [change(None, dict(B, TEAM="x" * 31))], [A, dict(B, TEAM="x" * 31)]),
    ],
)
def test_rejects_missed_changes_and_malformed_feeds(tmp_path, old, edits, expected):
    with pytest.raises(ValueError):
        attempt(tmp_path, old, edits, expected)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda base, delta: (base.rstrip(), delta),
        lambda base, delta: (base, delta.rstrip()),
        lambda base, delta: (base, b" " + delta),
        lambda base, delta: (base.replace(b'{"ACT_COMP":', b'{"ACT_COMP":null,"ACT_COMP":'), delta),
        lambda base, delta: (base, delta.replace(b'"op":', b'"op":"DELETE","op":')),
        lambda base, delta: (base, delta + b" " * 20000 + b"\n"),
    ],
)
def test_invalid_framing_even_when_input_hashes_match(tmp_path, mutate):
    with pytest.raises(ValueError):
        attempt(tmp_path, [A], [change(A, DONE)], [DONE], mutate=mutate)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["changes", "prior"]


def test_confirmed_empty_and_repopulated_feed(tmp_path):
    cleared = attempt(tmp_path, [A], [change(A, None)], [])
    assert cleared["deleted"] == 1 and not (tmp_path / "out").read_bytes()
    another = tmp_path / "next"
    another.mkdir()
    assert attempt(another, [], [change(None, B)], [B])["inserted"] == 1
    assert (another / "out").read_bytes() == ndjson([B])


def test_cli_rebuilds_once_and_rejects_incomplete_evidence(tmp_path, capsys):
    from tools.order_delta import main

    (tmp_path / "prior").write_bytes(ndjson([A, OTHER]))
    (tmp_path / "changes").write_bytes(ndjson([change(A, DONE), change(None, B), change(OTHER, None)]))
    expected = ndjson([DONE, B])
    confirmation = {
        "dataset": "master_task_list",
        "scope": SCOPE,
        "base_cutoff_utc": "2026-10-26T09:40:00Z",
        "cutoff_utc": CUT,
        "base_sha": sha256((tmp_path / "prior").read_bytes()).hexdigest(),
        "changes_sha": sha256((tmp_path / "changes").read_bytes()).hexdigest(),
        "content_sha": sha256(expected).hexdigest(),
        "rows": 2,
    }
    args = ["--scope", SCOPE, "--cutoff-utc", CUT]
    for name in ("prior", "changes", "output", "confirmation"):
        args.extend(["--" + name, str(tmp_path / name)])
    (tmp_path / "confirmation").write_bytes(canonical_bytes(confirmation))
    assert main(args) == 0
    assert (tmp_path / "output").read_bytes() == expected
    assert '"approved_stage_receipt":false' in capsys.readouterr().out
    (tmp_path / "confirmation").write_text("{}")
    assert main(args) == 2
    assert capsys.readouterr().err == "ORDER_REFRESH_REJECTED\n"
    assert (tmp_path / "output").read_bytes() == expected
