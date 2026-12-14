"""Published choices remain synchronized with the one grading implementation."""

from decimal import Decimal
from fractions import Fraction
from importlib import import_module

demo = import_module("evidence.30.grade_examples.build")


def test_examples_show_the_weight_split_relief_and_single_sequence_charge():
    assert demo.score.attainment_weight(demo.POLICY) == Fraction(3, 5)
    assert demo.score.adherence_weight(demo.POLICY) == Fraction(2, 5)
    assert demo.score.oos_rate(demo.POLICY) == Fraction(1, 10)
    cases = [demo.evaluate(case) for case in demo.CASES]
    assert [r.score for _, r in cases] == [
        Decimal(x) if x else None
        for x in ("100", "80", "60", "50", "100", "95", None, "33.3", "100", "53.3", "100", "95")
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
    assert 'id="pick8" type="radio" name="example" checked' in html
    assert demo.POLICIES["60/40"] is demo.POLICY
    assert demo.POLICIES["80/20"] == demo.load_policy(demo.HERE.parents[2], "grading-demo-v1")
    assert "60% throughput + 40% plan adherence" in html
    assert "Verified eligible blockers automatically reduce the target" in html
    assert "verified incorrect eTRAC assignment" in html
    assert "lost parts and damage caused by mechanics do not qualify for relief" in html
    assert "certification revocation" in html and "unexpected absence" in html
    for case in demo.CASES:
        if case.relief:
            assert not any(word in case.explanation.lower() for word in ("part", "kit", "delivery"))
    assert "unfinished predecessor on the same aircraft" in html
    assert "reports only" in html.lower()
    assert not any(word in html.lower() for word in ("pending", "manual", "review", "approved"))
    for index in range(len(demo.CASES)):
        assert f'<article id="case{index}"' in html
        assert f'id="pick{index}"' in html and f"main:has(#pick{index}:checked) #case{index}" in html


def test_comparison_uses_the_same_facts_and_labels_only_the_control_active():
    import re

    for index, case in enumerate(demo.CASES):
        facts, control = demo.evaluate(case)
        output = demo.compare_splits(facts)
        assert output.count('class="active"') == 1
        assert '<div class="active"><span>60/40</span>' in output
        assert re.findall(r"<span>(.+?)</span>", output) == list(demo.POLICIES)
        numbers = re.findall(r"<strong>(.+?)</strong>", output)
        if index == 1:
            assert numbers == ["80.0", "82.5", "85.0", "87.5", "90.0"]
        elif index == 2:
            assert numbers == ["60.0", "65.0", "70.0", "75.0", "80.0"]
        elif index == 9:
            assert numbers == ["53.3", "55.0", "56.7", "58.3", "60.0"]
        elif index == 11:
            assert numbers == ["95.0", "90.0", "90.0", "90.0", "90.0"]
        else:
            assert numbers == [str(control.score) if facts.D else "—"] * 5


def test_reports_and_verified_blockers_have_the_same_work_record():
    for index, extra in ((7, 0), (9, 100)):
        reported, excused = demo.CASES[index : index + 2]
        assert (
            reported._replace(title=excused.title, explanation=excused.explanation, relief="BC")
            == excused
        )
        current, before = demo.evaluate(reported)
        revised, after = demo.evaluate(excused)
        assert current.Cp == revised.Cp == 100
        assert current.Uc == revised.Uc == extra
        assert current.B == revised.B == 300
        assert (current.E, current.D) == (0, 300)
        assert (revised.E, revised.D) == (200, 100)
        assert before.H == Fraction(1, 3) and after.H == after.A == 1
        assert before.A == (Fraction(2, 3) if extra else Fraction(1, 3))
    html = demo.panel(8, demo.CASES[8], *demo.evaluate(demo.CASES[8]))
    assert "Jobs worked</dt><dd>3 · A, B, C" in html
    assert "Verified done</dt><dd>1 · A" in html
    assert "Automatic relief</dt><dd>200 min" in html
    assert "Net expected</dt><dd>100 min" in html
    for case in demo.CASES:
        assert set(case.earned + case.extras) <= set(case.worked)
        assert set(case.relief) <= set(case.plan) - set(case.earned)
        assert not set(case.extras) & set(case.plan)


def test_excused_relief_cannot_enlarge_the_current_sequence_deduction():
    clean, full = demo.evaluate(demo.CASES[5])
    case = demo.CASES[11]
    reduced, result = demo.evaluate(case)
    assert clean.O == reduced.O == 10
    assert clean.B == reduced.B == 200
    assert (clean.D, reduced.D) == (200, 100)
    assert result.base == full.base == 100
    assert result.score == full.score == 95
    html = demo.panel(11, case, reduced, result)
    assert "10 min ÷ 200 min before relief" in html
    assert "three trials use minutes after relief for sequence charges" in html
