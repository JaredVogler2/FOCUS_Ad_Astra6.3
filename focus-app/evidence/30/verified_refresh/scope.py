"""Match synthetic business identity across fresh restores without changing any login."""

import re
from contextlib import contextmanager
from unittest.mock import patch

from tools import benchmark_replica as replica

_SCOPE = re.compile(
    r"(SITE=DEMO;PROGRAM=787:(?:dated(?:-722-demo)?-(?:1|50)|released-135000-50)-2601027:)[0-9a-f]{32}:0"
)


@contextmanager
def fixed_scope():
    """Only for the single-sample experiment after a clean FOCUS_VERIFY restore."""
    original = replica.replace
    assigned = []

    def replace(config, **values):
        if not assigned and set(values) == {"scope_key"}:
            match = _SCOPE.fullmatch(values["scope_key"])
            if not match or config.mode != "fixture" or config.role != "app":
                raise ValueError("UNSUPPORTED_FIXTURE_SCOPE")
            # Immutable economics is scoped. A new nonce changes both captured feeds.
            values["scope_key"] = match[1] + "b4621f0ca9bb4518a4cf03d17b18d722:0"
            assigned.append(values["scope_key"])
        return original(config, **values)

    with patch.object(replica, "replace", replace):
        yield
    if len(assigned) != 1:
        raise ValueError("FIXTURE_SCOPE_NOT_SET")
