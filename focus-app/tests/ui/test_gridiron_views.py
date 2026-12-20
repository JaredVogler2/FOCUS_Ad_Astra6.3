"""Exercise the eight optional views through the authenticated web app."""

import re

import pytest

from tests.ui.check_workflows import matrix_receipt
from tests.ui.gridiron_league_cases import (
    gridiron_odd_league,
    test_counts_derived,
    test_labels_and_templates,
    test_revised_results_visible,
    test_server_ordering_only,
    test_unknown_neutral_notplayed_render,
)
from tests.ui.gridiron_matrix import league_matrix
from tests.ui.test_gridiron_contrast import STATIC

__all__ = (
    "gridiron_odd_league",
    "test_counts_derived",
    "test_labels_and_templates",
    "test_revised_results_visible",
    "test_server_ordering_only",
    "test_unknown_neutral_notplayed_render",
)


@pytest.fixture(scope="module", params=("gr-player", "gr-lead"))
def matrix(request, browser, gridiron_site):
    result = league_matrix(
        browser, gridiron_site, (375, 390, 820, 1280), ("ios", "classic"), persona=request.param
    )
    assert result["persona"] == request.param
    return result


def test_gridiron_browser_matrix(matrix, record_testsuite_property):
    record_testsuite_property(matrix["persona"] + "-matrix", matrix_receipt(matrix))
    assert len(matrix["views"]) == 8 and len(matrix["checks"]) == 64
    assert matrix["failed"] == 0, [c for c in matrix["checks"] if not c["passed"]]


def test_ui_vocabulary(matrix):
    assert all(
        "Unexpected vocabulary or unexpanded template" not in c["reasons"] for c in matrix["checks"]
    )
    assert all("sha256" in c for c in matrix["checks"])


def test_no_external_requests(matrix):
    assert matrix["network"]["request_count"] > 0
    assert matrix["network"]["external"] == []
    for path in (STATIC / "css").glob("gridiron*.css"):
        assert not re.search(
            r"""@import|url\(\s*['"]?\s*(?:https?:)?//""", path.read_text(), re.IGNORECASE
        )
