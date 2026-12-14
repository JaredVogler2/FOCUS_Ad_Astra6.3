"""Check the period reader against the full decoder for signed and corrupted projections."""

from dataclasses import replace
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, encode_plain, strict_loads
from focus.data.payloads import PayloadError
from focus.data.performance_store import _checked, _period_reader
from focus.data.sql import SqlError
from tests.integration.test_performance_rollup import _save, svc

__all__ = ("svc",)


def _binding(e):
    return (e.team, e.shift_id, e.revision, canonical_bytes(e.components))


def _read(checked, e, raw):
    return checked(e.evaluation_id, raw, sha256(raw).hexdigest(), *_binding(e))


@pytest.mark.parametrize("gap", [True, False])
def test_projection_matches_full_decode(svc, gap):
    checked = _period_reader(svc.settings.scope_key)
    for team in ("B", "D", "PROD-A"):
        e = _save(svc, team=team, gap=gap)
        raw = canonical_bytes(e)
        assert (
            _read(checked, e, raw)
            == _checked(e.scope_key, e.evaluation_id, raw, sha256(raw).hexdigest())
            == e
        )
        with pytest.raises(PayloadError, match="PAYLOAD_SHA_MISMATCH"):
            checked(e.evaluation_id, raw, "a" * 64, *_binding(e))
        with pytest.raises(PayloadError, match="NONCANONICAL_PAYLOAD"):
            _read(checked, e, raw + b" ")
        for altered in (
            replace(e, team="wrong"),
            replace(e, shift_id="wrong"),
            replace(e, components=replace(e.components, B=e.components.B + 1)),
        ):
            with pytest.raises(SqlError, match="ROW_EVALUATION_MISMATCH"):
                _read(checked, altered, raw)
        with pytest.raises(SqlError, match="ROW_EVALUATION_MISMATCH"):
            _read(_period_reader(e.scope_key.lower()), e, raw)


def test_summary_rejects_resealed_invalid_projections(svc):
    e = _save(svc)
    doc = strict_loads(canonical_bytes(e))
    checked = _period_reader(svc.settings.scope_key)
    for raw in (
        b'{"revision":1,' + canonical_bytes(e)[1:],
        encode_plain(dict(doc, revision=True)),
        encode_plain(dict(doc, extra=True)),
        encode_plain(dict(doc, cutoff_utc=doc["cutoff_utc"].replace("Z", "+00:00"))),
        encode_plain(dict(doc, score="12345")),
        encode_plain(dict(doc, components=dict(doc["components"], Cp={"num": 2, "den": 4}))),
        encode_plain(dict(doc, status_reasons=[1])),
    ):
        with pytest.raises(ValueError):
            _checked(e.scope_key, e.evaluation_id, raw, sha256(raw).hexdigest())
        with pytest.raises(ValueError):
            _read(checked, e, raw)
