"""Only the generated business scope may be matched across empty restored databases."""

from dataclasses import replace
from importlib import import_module
from uuid import uuid4

import pytest

from focus.config import load_settings
from tools import benchmark_replica as replica

fixed_scope = import_module("evidence.30.verified_refresh.scope").fixed_scope


@pytest.mark.parametrize("tag", ["dated-1", "dated-722-demo-50", "released-135000-50"])
def test_equal_scope_with_independent_sql_accounts_and_unmodified_sample_suffixes(tag):
    cfg = load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    expected = []
    for _ in range(2):
        with fixed_scope():
            current = replica.replace(cfg, scope_key=f"{cfg.scope_key}:{tag}-2601027:{uuid4().hex}:0")
            expected.append(current.scope_key)
            assert replica.replace(current, role="signer").role == "signer"
            assert replica.sample_config(current, 2).scope_key == current.scope_key[:-1] + "2"
            assert replica.uuid4 is uuid4
        assert replica.replace is replace
    assert expected[0] == expected[1]


@pytest.mark.parametrize(
    "role,mode,scope",
    [
        ("app", "live", "SITE=DEMO;PROGRAM=787"),
        ("signer", "fixture", "SITE=DEMO;PROGRAM=787"),
        ("app", "fixture", "different"),
    ],
)
def test_scope_trial_refuses_other_environments(role, mode, scope):
    cfg = replace(load_settings({}), role=role, mode=mode)
    with pytest.raises(ValueError, match="UNSUPPORTED_FIXTURE_SCOPE"), fixed_scope():
        replica.replace(cfg, scope_key=f"{scope}:dated-1-2601027:{uuid4().hex}:0")
    assert replica.replace is replace
