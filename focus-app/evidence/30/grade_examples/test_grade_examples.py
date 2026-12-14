"""Published choices remain synchronized with the one grading implementation."""

from decimal import Decimal
from fractions import Fraction
from importlib import import_module

demo = import_module("evidence.30.grade_examples.build")


def test_examples_show_the_weight_split_relief_and_single_sequence_charge():
    assert demo.score.attainment_weight(demo.POLICY) == Fraction(4, 5)
    assert demo.score.adherence_weight(demo.POLICY) == Fraction(1, 5)
    assert demo.score.oos_rate(demo.POLICY) == Fraction(1, 10)
    cases = [demo.evaluate(case) for case in demo.CASES]
    assert [r.score for _, r in cases] == [
        Decimal(x) if x else None for x in ("100", "90", "80", "50", "100", "95", None)
    ]
    assert cases[1][1].A == 1 and cases[1][1].H == Fraction(1, 2)
    assert cases[2][0].Cp == 0 and cases[2][0].Uc == 200
    assert cases[4][0].D == cases[4][0].E == 100
    assert cases[5][0].O == 10
    assert cases[6][0].D == 0 and cases[6][1] is demo.score.NEUTRAL


def test_archived_explorer_rebuilds_offline():
    html = demo.render()
    assert (demo.HERE / "shift-score.html").read_text(encoding="utf-8") == html
    assert (
        "@@" not in html and "http://" not in html and "https://" not in html and "<script" not in html
    )
    assert html.count(" checked") == 1
    for index in range(len(demo.CASES)):
        assert f'<article id="case{index}"' in html
        assert f'id="pick{index}"' in html and f"main:has(#pick{index}:checked) #case{index}" in html


def test_comparison_uses_the_same_facts_and_labels_only_the_control_active():
    import re

    for index, case in enumerate(demo.CASES):
        facts, control = demo.evaluate(case)
        output = demo.compare_splits(facts)
        assert output.count('class="active"') == 1
        assert '<div class="active"><span>80/20</span>' in output
        assert re.findall(r"<span>(.+?)</span>", output) == list(demo.POLICIES)
        numbers = re.findall(r"<strong>(.+?)</strong>", output)
        if index == 1:
            assert numbers == ["80.0", "82.5", "85.0", "87.5", "90.0"]
        elif index == 2:
            assert numbers == ["60.0", "65.0", "70.0", "75.0", "80.0"]
        else:
            assert numbers == [str(control.score) if facts.D else "—"] * 5
