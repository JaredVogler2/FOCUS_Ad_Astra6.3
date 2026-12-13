"""Synthetic producer contract through the existing reader and dependency engine."""

import sys
from datetime import datetime
from hashlib import sha256
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data.datasets import FixtureDatasetReader
from focus.data.source_sql import source_sort_key
from focus.data.source_values import RowHasher
from tests.unit.test_template import census_for, instantiate, planning
from tools.pnet_export import (
    RELATIONS,
    SPEC,
    ExportError,
    Profile,
    export_cursor,
    export_query,
    export_rows,
    main,
    validate_export,
)

ZONE = "America/New_York"
CUT = "2026-10-26T10:00:00Z"
OPTIONS = {"captured_at_utc": CUT, "source_timezone": ZONE}


def pair(**changes):
    return {
        "PREDECESSOR_SOI": "A",
        "SUCCESSOR_SOI": "B",
        "MINOR_MODEL": "9",
        "RELATIONSHIP_TYPE": "FINISH <= START",
        "IS_HARD": "Y",
        "OFFSET_MINUTES": -5,
        "LOAD_TIMESTAMP": "2026-10-26T05:59:59.321",
        **changes,
    }


def read(path):
    result = FixtureDatasetReader().capture(SPEC, path, datetime.fromisoformat(CUT))
    assert result.status == "ROWS" and not result.errors
    return result


def test_full_ordinal_hash_and_stable_bytes_for_unsorted_pairs_with_duplicates(tmp_path):
    names = ("A", "a", "A ", "Ā", "東京", "Z", "Å")
    rows = [
        pair(
            PREDECESSOR_SOI=names[n % 7],
            MINOR_MODEL=str(8 + n % 3),
            OFFSET_MINUTES=n % 4 - 2,
            ORIGINAL_PRED_JOBNUMBER="XX" if n % 5 else None,
        )
        for n in range(96)
    ]
    rows += [rows[0], rows[1] | {"LOAD_TIMESTAMP": "2026-10-26 05:59:59.321"}]
    spilled, single = tmp_path / "spill", tmp_path / "single"
    result = export_rows(iter(rows), spilled, batch_size=2, **OPTIONS)
    assert result == export_rows(reversed(rows), single, **OPTIONS) == validate_export(spilled)
    assert result["receipt_type"] == "PNET_PRODUCER_LOCAL_V1"
    assert result["approved_stage_receipt"] is False
    assert result["model_counts"] == {"8": 33, "9": 33, "10": 32}
    assert result["rows"] == len(rows)
    assert result["order_by"] == list(SPEC.order_by)
    assert result["latest_load_utc"] == "2026-10-26T09:59:59.321000Z"
    for path in spilled.iterdir():
        assert path.read_bytes() == (single / path.name).read_bytes()
    doc = strict_loads((spilled / "pnet_dag.json").read_bytes())
    assert doc["columns"] == list(SPEC.projection)
    assert doc["rows"] == sorted(doc["rows"], key=lambda r: source_sort_key(SPEC, r))
    capture = read(spilled)
    audit = [strict_loads(line) for line in (spilled / "audit.jsonl").read_bytes().splitlines()]
    raw_hash = sha256()
    hasher = RowHasher(SPEC.projection)
    for i, (row, ref) in enumerate(zip(capture.rows, audit, strict=True)):
        encoded = canonical_bytes(ref["raw"])
        hasher.add(row)
        raw_hash.update(encoded + b"\n")
        assert ref["ordinal"] == i
        assert ref["raw_sha"] == sha256(encoded).hexdigest()
        assert ref["canonical_sha"] == sha256(canonical_bytes(row)).hexdigest()
        assert row["PRED_MINOR_MODEL"] == row["SUC_MINOR_MODEL"] == ref["raw"]["MINOR_MODEL"]
        assert row["ORIGINAL_PRED_JOBNUMBER"] == ref["raw"]["ORIGINAL_PRED_JOBNUMBER"]
        assert row["ORIGINAL_SUC_JOBNUMBER"] is None
    assert raw_hash.hexdigest() == result["raw_sha"]
    assert result["content_sha"] == capture.content_sha == hasher.hexdigest()
    assert sorted(map(canonical_bytes, rows)) == sorted(
        canonical_bytes(entry["raw"]) for entry in audit
    )


def test_effective_pairs_stay_local_and_duplicate_evidence_reaches_graph(tmp_path):
    policy = planning()
    assert RELATIONS == policy.map("edges.relationship_map").keys()
    assert set(policy.map("edges.hard_flag_map")) == {"Y", "N"}
    rows = [pair(), pair(IS_HARD="N"), pair(MINOR_MODEL="10", RELATIONSHIP_TYPE="START <= START")]
    out = tmp_path / "x"
    export_rows(rows, out, **OPTIONS)
    census = census_for(policy, L1=("8", "AB"), L2=("9", "AB"), L3=("9", "AB"), L4=("10", "AB"))
    edges, notes, counts, _ = instantiate(policy, census, read(out).rows)
    assert counts["duplicates_merged"] == 2
    assert {n.code for n in notes} == {"EDGE_HARDNESS_DUPLICATE"}
    assert sorted((e.line, e.type, e.lag_minutes, e.hard, len(e.evidence)) for e in edges) == [
        (2, "FS", -5, True, 2),
        (3, "FS", -5, True, 2),
        (4, "SS", -5, True, 1),
    ]
    for edge in edges:
        assert edge.pred_job == census.job_index[edge.line, "A"]
        assert edge.succ_job == census.job_index[edge.line, "B"]


def test_ten_column_source_preserves_unknowns_effectivity_and_diagnostics(tmp_path):
    row = {name: pair().get(name) for name in SPEC.projection}
    rows = [
        row | {"OFFSET_MINUTES": None},
        row | {"PRED_MINOR_MODEL": "9", "SUC_MINOR_MODEL": "10", "IS_HARD": None},
        row | {"RELATIONSHIP_TYPE": "FS"},
        row | {"PREDECESSOR_SOI": "B", "SUCCESSOR_SOI": "C", "IS_HARD": "?"},
    ]
    out = tmp_path / "x"
    result = export_rows(rows, out, **OPTIONS)
    assert result["input_format"] == "pnet-v1" and result["model_counts"] == {"other": 4}
    captured = read(out)
    assert sorted(map(canonical_bytes, captured.rows)) == sorted(map(canonical_bytes, rows))
    policy = planning()
    census = census_for(policy, L1=("9", "ABC"))
    edges, _, _, book = instantiate(policy, census, captured.rows)
    assert [(e.type, e.lag_minutes) for e in edges] == [("FS", 0)]
    assert "EDGE_TYPE_UNSUPPORTED" in str(book.reasons(census.job_index[1, "B"]))
    assert "EDGE_HARDNESS_UNKNOWN" in str(book.reasons(census.job_index[1, "C"]))
    with pytest.raises(ExportError, match="RAW_PROFILE_FORBIDDEN"):
        export_rows(rows, tmp_path / "profile", profile=Profile("declared", "N"), **OPTIONS)


def test_only_declared_absent_pair_fields_use_profile(tmp_path):
    out = tmp_path / "x"
    raw = {k: v for k, v in pair().items() if k not in ("IS_HARD", "OFFSET_MINUTES")}
    profile = Profile("DEMO/IE-042", "N", 12)
    manifest = export_rows([raw], out, profile=profile, **OPTIONS)
    assert manifest["profile"] == {
        "reference": "DEMO/IE-042",
        "is_hard": "N",
        "offset_minutes": 12,
        "version": "pairs-profile-v1",
    }
    (row,) = read(out).rows
    assert (row["IS_HARD"], row["OFFSET_MINUTES"]) == ("N", 12)
    assert strict_loads((out / "audit.jsonl").read_bytes())["raw"] == raw
    for supplied in ([raw | {"IS_HARD": None}], [pair()]):
        with pytest.raises(ExportError, match="PROFILE_CONFLICT"):
            export_rows(supplied, tmp_path / "bad", profile=profile, **OPTIONS)
    with pytest.raises(ExportError, match="SCHEMA_DRIFT"):
        export_rows([raw], tmp_path / "bad", **OPTIONS)
    with pytest.raises(ExportError, match="SCHEMA_DRIFT"):
        export_rows([raw], tmp_path / "bad", profile=Profile("A", "Y"), **OPTIONS)


@pytest.mark.parametrize(
    "changes",
    [
        {"MINOR_MODEL": 9},
        {"MINOR_MODEL": "11"},
        {"MINOR_MODEL": None},
        {"RELATIONSHIP_TYPE": "FS"},
        {"RELATIONSHIP_TYPE": "FINISH-START"},
        {"RELATIONSHIP_TYPE": "FINISH <= START "},
        {"RELATIONSHIP_TYPE": None},
        {"IS_HARD": "y"},
        {"IS_HARD": True},
        {"IS_HARD": None},
        {"OFFSET_MINUTES": "0"},
        {"OFFSET_MINUTES": 0.5},
        {"OFFSET_MINUTES": False},
        {"OFFSET_MINUTES": None},
        {"OFFSET_MINUTES": 2**31},
        {"OFFSET_MINUTES": -(2**31) - 1},
        {"PREDECESSOR_SOI": " "},
        {"SUCCESSOR_SOI": "z" * 31},
        {"LOAD_TIMESTAMP": "2026-10-26T05:59:59.3211"},
        {"LOAD_TIMESTAMP": None},
        {"SOURCE_REVISION": 1},
        {"LINE_NUMBER": 1},
    ],
)
def test_no_repair_or_partial_output_on_bad_second_row(tmp_path, changes):
    with pytest.raises(ExportError, match="input ordinal 1"):
        export_rows([pair(), pair(**changes)], tmp_path / "out", batch_size=1, **OPTIONS)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "kwargs",
    [
        {"reference": "x"},
        {"reference": "", "is_hard": "N"},
        {"reference": "x", "is_hard": "n"},
        {"reference": "x", "offset_minutes": True},
        {"reference": "x", "offset_minutes": 0, "version": "v2"},
    ],
)
def test_profile_is_versioned_and_explicit(kwargs):
    with pytest.raises(ExportError):
        Profile(**kwargs)


def test_source_timezone_and_dst_counts_do_not_rewrite_loads(tmp_path):
    out = tmp_path / "out"
    stamp = "2026-11-01T01:51:31.000"
    rows = [pair(LOAD_TIMESTAMP=stamp, RELATIONSHIP_TYPE=r) for r in RELATIONS]
    result = export_rows(rows, out, source_timezone=ZONE, captured_at_utc="2026-11-01T09:00:00Z")
    assert result["latest_load_utc"] == "2026-11-01T05:51:31Z"
    assert result["conversions"] == {"pnet_dag": {"SHIFT_FORWARD": 0, "FIRST_OCCURRENCE": 6}}
    assert all(row["LOAD_TIMESTAMP"] == stamp for row in read(out).rows)
    for changes in (
        {"source_timezone": ""},
        {"source_timezone": "No/Zone"},
        {"captured_at_utc": "2026-11-01T01:51:31"},
        {"captured_at_utc": "2026-11-01T01:51:31-07:00"},
    ):
        with pytest.raises(ValueError):
            export_rows(rows, tmp_path / "bad", **(OPTIONS | changes))


@pytest.mark.parametrize("target", ["manifest.json", "audit.jsonl", "pnet_dag.json"])
def test_replay_rejects_tampering_and_does_not_overwrite(target, tmp_path):
    out = tmp_path / "out"
    export_rows([pair()], out, **OPTIONS)
    digest = sha256((out / "manifest.json").read_bytes()).hexdigest()
    validate_export(out, manifest_sha=digest)
    with pytest.raises(ExportError, match="MANIFEST_SHA_MISMATCH"):
        validate_export(out, manifest_sha="0" * 64)
    path = out / target
    data = path.read_bytes()
    changed = (
        data.replace(b'"approved_stage_receipt":false', b'"approved_stage_receipt":true')
        if target == "manifest.json"
        else data.replace(b'"OFFSET_MINUTES":-5', b'"OFFSET_MINUTES":-4')
    )
    assert changed != data
    path.write_bytes(changed)
    with pytest.raises(ExportError):
        validate_export(out)
    with pytest.raises(ExportError, match="OUTPUT_EXISTS"):
        export_rows([pair()], out, **OPTIONS)
    assert path.read_bytes() == changed


def test_replay_checks_duplicate_order_and_individual_audit_digests(tmp_path):
    out = tmp_path / "out"
    export_rows([pair(), pair(), pair(SUCCESSOR_SOI="C")], out, **OPTIONS)
    audit = out / "audit.jsonl"
    original = audit.read_bytes()
    for changed in (
        b"".join(reversed(original.splitlines(True))),
        original.replace(b'"ordinal":1', b'"ordinal":2'),
        original.replace(b'"canonical_sha":"', b'"canonical_sha":"0'),
        b"".join(original.splitlines(True)[:-1]),
    ):
        audit.write_bytes(changed)
        with pytest.raises(ExportError):
            validate_export(out)


class Cursor:
    def __init__(self, n=7):
        self.description = [(key,) for key in pair()]
        self.records = [
            tuple(pair(PREDECESSOR_SOI=str(i), LOAD_TIMESTAMP=datetime(2026, 10, 26, 6)).values())
            for i in range(n)
        ]
        self.sizes = []
        self.sql = []
        self.closed = False

    def execute(self, sql):
        self.sql.append(sql)

    def fetchmany(self, size):
        self.sizes.append(size)
        batch, self.records = self.records[:size], self.records[size:]
        return batch

    def close(self):
        self.closed = True


def test_cursor_uses_one_complete_bounded_read(tmp_path):
    cursor = Cursor()
    result = export_cursor(cursor, tmp_path / "x", batch_size=3, **OPTIONS)
    assert result["rows"] == 7 and cursor.sizes == [3, 3, 3, 3]
    assert result["content_sha"] == read(tmp_path / "x").content_sha
    assert not cursor.closed
    for size in (0, -1, True, 5001):
        with pytest.raises(ExportError, match="INVALID_BATCH_SIZE"):
            export_cursor(cursor, tmp_path / "bad", batch_size=size, **OPTIONS)


def test_cursor_rejects_failure_and_uncertified_empty(tmp_path):
    class Interrupted(Cursor):
        def fetchmany(self, size):
            if self.sizes:
                raise RuntimeError("do not log sensitive driver diagnostics")
            return super().fetchmany(size)

    duplicate, short, extra = Cursor(), Cursor(), Cursor()
    duplicate.description[-1] = duplicate.description[0]
    short.records[-1] = ()
    extra.nextset = lambda: True
    for cursor, code in (
        (Cursor(0), "UNCERTIFIED_EMPTY"),
        (Interrupted(), "SOURCE_QUERY_FAILED"),
        (duplicate, "DUPLICATE_COLUMN"),
        (short, "SCHEMA_DRIFT"),
        (extra, "MULTIPLE_RESULTS"),
    ):
        with pytest.raises(ExportError, match=code) as exc:
            export_cursor(cursor, tmp_path / "bad", batch_size=2, **OPTIONS)
        assert "sensitive" not in str(exc.value)
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM x",
        "SELECT * FROM x",
        "SELECT a FROM x; DROP TABLE y",
        "SELECT TOP 1 a FROM x",
        "SELECT a FROM x SAMPLE 2",
        "CALL x()",
        "SELECT a FROM x OFFSET 4 ROWS",
        "SELECT a INTO b FROM x",
    ],
)
def test_block_non_reads_and_explicit_row_limits_before_connection(query, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "teradatasql", None)
    with pytest.raises(ExportError, match="READ_REQUIRED|READ_ONLY_QUERY_REQUIRED"):
        export_query(query, tmp_path / "out", **OPTIONS)
    assert not list(tmp_path.iterdir())


def test_cli_query_opens_closes_once_and_keeps_secrets_out_of_exchange(tmp_path, monkeypatch, capsys):
    cur = Cursor()
    calls = []
    conn = SimpleNamespace(cursor=lambda: cur, close=lambda: calls.append("close"))

    def connect(**kwargs):
        calls.append("connect")
        assert kwargs.keys() == {"host", "user", "password", "sslmode", "sslca"}
        assert kwargs["sslmode"] == "VERIFY-FULL" and kwargs["sslca"] == "test-marker"
        return conn

    monkeypatch.setitem(sys.modules, "teradatasql", SimpleNamespace(connect=connect))
    for key in ("HOST", "USER", "PASSWORD", "SSLCA"):
        monkeypatch.setenv("PNET_TD_" + key, "test-marker")
    query = "SELECT " + ", ".join(pair()) + " FROM operator_supplied_view;"
    sql = tmp_path / "query.sql"
    sql.write_text(query)
    out = tmp_path / "out"
    args = ["--output", str(out), "--source-timezone", ZONE, "--captured-at-utc", CUT]
    assert main(["export", "--query", str(sql), *args]) == 0
    digest = strict_loads(capsys.readouterr().out)["manifest_sha"]
    assert calls == ["connect", "close"] and cur.closed and cur.sql == [query]
    assert validate_export(out)["query_sha"] == sha256(query.encode()).hexdigest()
    assert main(["verify", str(out), "--manifest-sha", digest]) == 0
    assert all(
        b"test-marker" not in path.read_bytes() and b"operator_supplied_view" not in path.read_bytes()
        for path in out.iterdir()
    )

    def failure(**kwargs):
        raise RuntimeError("test-marker")

    monkeypatch.setitem(sys.modules, "teradatasql", SimpleNamespace(connect=failure))
    assert main(["export", "--query", str(sql), "--output", str(tmp_path / "bad"), *args[2:]]) == 2
    captured = capsys.readouterr()
    assert "test-marker" not in captured.out + captured.err
    assert "SOURCE_QUERY_FAILED" in captured.err


def test_offline_jsonl_profile_and_strict_input(tmp_path, capsys):
    source = tmp_path / "input.jsonl"
    profile = tmp_path / "profile.json"
    output = tmp_path / "out"
    profile.write_bytes(
        canonical_bytes({"version": "pairs-profile-v1", "reference": "A1", "is_hard": "N"})
    )
    args = [
        "export",
        "--input-jsonl",
        str(source),
        "--profile",
        str(profile),
        "--output",
        str(output),
        "--source-timezone",
        ZONE,
        "--captured-at-utc",
        CUT,
    ]
    for bad in (b'{"x":1,"x":2}', b'{"x":0.1}', b"a" * 20000):
        source.write_bytes(bad)
        assert main(args) == 2
        assert not output.exists()
    source.write_bytes(canonical_bytes({k: v for k, v in pair().items() if k != "IS_HARD"}) + b"\n")
    assert main(args) == 0
    assert read(output).rows[0]["IS_HARD"] == "N"
    assert capsys.readouterr().out


def test_upstream_control_count_required_to_match_when_supplied(tmp_path):
    for expected in (True, 0, -1, 1, 3):
        with pytest.raises(ExportError, match="ROW_COUNT"):
            export_rows([pair(), pair()], tmp_path / "x", expected_rows=expected, **OPTIONS)
        assert not list(tmp_path.iterdir())
    result = export_rows([pair(), pair()], tmp_path / "x", expected_rows=2, **OPTIONS)
    assert result["expected_rows"] == result["rows"] == 2
