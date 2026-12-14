"""Render an offline explorer from canonical demonstration results. No client-side score calculation."""

from datetime import UTC, datetime
from fractions import Fraction
from html import escape
from pathlib import Path
from typing import NamedTuple

from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance import score
from focus.policy import load_policy

from ..weights_next.comparison import POLICIES as TRIALS

HERE = Path(__file__).resolve().parent
POLICY = load_policy(HERE.parents[2], "grading-demo-v2")
POLICIES = {**TRIALS, "60/40": POLICY, "80/20": load_policy(HERE.parents[2], "grading-demo-v1")}
GOAL = digest_id("GOAL", "grade-examples")
SHIFT = "DEMO:2026-10-26:S1"
EFFORT = Fraction(100)


class Case(NamedTuple):
    title: str
    worked: str
    earned: str
    explanation: str
    extras: str = ""
    relief: str = ""
    sequence: bool = False
    plan: str = "AB"


CASES = (
    Case("Both planned", "AB", "AB", "The team finished A and B. Both passed verification."),
    Case(
        "One replacement",
        "AC",
        "A",
        "C replaces B in the output total. Only A counts toward the plan, so adherence falls to half.",
        extras="C",
    ),
    Case(
        "Only extras",
        "CD",
        "",
        "C and D fill the output target. Neither was on the plan, so the team earns no adherence points.",
        extras="CD",
    ),
    Case(
        "One job only",
        "A",
        "A",
        "The team completed A and received no relief for B. Both measures fall to half.",
    ),
    Case(
        "One excused",
        "A",
        "A",
        "Records confirm that B needed an unfinished predecessor on the same aircraft. "
        "FOCUS automatically excuses B. A covers all 100 remaining minutes.",
        relief="B",
    ),
    Case(
        "Out of sequence",
        "AB",
        "AB",
        "The team chose to start B out of sequence. Both completions count. The charge on B "
        "equals 10 standard minutes, or five points on this plan.",
        sequence=True,
    ),
    Case(
        "All excused",
        "",
        "",
        "Attendance records confirm an unexpected absence. The mechanic assigned to both jobs "
        "had no qualified replacement. Both jobs are excused, so this shift has no grade.",
        relief="AB",
    ),
    Case(
        "Reports only",
        "ABC",
        "A",
        "The team worked on all three jobs and finished A. The crew reported a certification "
        "loss on B and C. The records do not confirm it, so the target stays at 300 minutes.",
        plan="ABC",
    ),
    Case(
        "Two excused",
        "ABC",
        "A",
        "The team worked on all three jobs and finished A. Records confirm that an unexpected "
        "certification revocation stopped work on B and C. FOCUS automatically excuses both "
        "misses, so A covers the remaining target.",
        plan="ABC",
        relief="BC",
    ),
    Case(
        "Reports + extra",
        "ABCD",
        "A",
        "A and the eligible extra D passed verification. The reported certification loss for "
        "B and C lacks supporting evidence. D raises throughput. Only A earns adherence credit.",
        plan="ABC",
        extras="D",
    ),
    Case(
        "Excused + extra",
        "ABCD",
        "A",
        "Records confirm an unexpected certification revocation stopped B and C. Both are "
        "excused. A covers the remaining target. D needed no such certification and counts "
        "as extra work, but throughput has reached its cap.",
        plan="ABC",
        extras="D",
        relief="BC",
    ),
    Case(
        "Excused + sequence",
        "B",
        "B",
        "A verified absence unexpectedly left A without its assigned mechanic or a replacement. "
        "A is excused. The team chose to start B out of sequence and finished it. The 10-minute "
        "charge costs five points on the original 200 minutes, or ten under the older rule.",
        relief="A",
        sequence=True,
    ),
)


def phase(name):
    return PhaseKey(JobKey("DEMO", "787", 1001, name, None, None, None, None), "WORK", 0)


def evaluate(case):
    units = [
        UnitFact(
            GOAL,
            digest_id("UNIT", (GOAL, name)),
            "EARNED" if name in case.earned else "MISSED",
            EFFORT,
            (),
            approved=name in case.relief,
        )
        for name in case.plan
    ]
    extra = [
        OffplanFact(digest_id("EVT", name), phase(name), "PROD", SHIFT, EFFORT, (), True)
        for name in case.extras
    ]
    violations = []
    if case.sequence:
        violations.append(
            OosFact(
                digest_id("SQV", "start"),
                phase("B"),
                datetime(2026, 10, 26, 11, tzinfo=UTC),
                GOAL,
                units[1].unit_id,
                EFFORT,
                True,
                True,
                "SYNTHETIC",
            )
        )
    facts = score.components(units, extra, violations, POLICY)
    return facts, score.formula(facts.B, facts.E, facts.Cp, facts.Uc, facts.O, POLICY)


def percent(value):
    return f"{float(value):.0%}" if (100 * value).denominator == 1 else f"{float(value):.1%}"


def meter(title, value, weight, note, color):
    amount = "—" if value is None else percent(value)
    width = "0%" if value is None else amount
    return f"""<div class="metric">
    <div class="pair"><strong>{title} <small>× {percent(weight)}</small></strong>
    <b>{amount}</b></div>
    <div class="track" aria-hidden="true"><div class="{color}" style="width:{width}"></div></div>
    <p>{note}</p></div>"""


def compare_splits(facts):
    # Precompute every trial in the canonical scorer. No formula lives in HTML.
    cells = []
    for key, policy in POLICIES.items():
        result = score.formula(facts.B, facts.E, facts.Cp, facts.Uc, facts.O, policy)
        number = str(result.score) if result.score is not None else "—"
        band = result.grade if result.grade else "Neutral"
        active = ' class="active"' if policy == POLICY else ""
        cells.append(
            f"<div{active}><span>{key}</span><strong>{number}</strong><small>{band}</small></div>"
        )
    return "".join(cells)


def panel(index, case, facts, result):
    title, note = case.title, case.explanation
    value = "Neutral" if result is score.NEUTRAL else str(result.score)
    through = meter(
        "Throughput",
        getattr(result, "A", None),
        score.attainment_weight(POLICY),
        f"({facts.Cp} planned + {facts.Uc} eligible extra) ÷ {facts.D} expected"
        if facts.D
        else "No target",
        "green",
    )
    adherence = meter(
        "Plan adherence",
        getattr(result, "H", None),
        score.adherence_weight(POLICY),
        f"{facts.Cp} planned ÷ {facts.D} expected" if facts.D else "No target",
        "blue",
    )

    def count(names):
        return f"{len(names)} · {', '.join(names)}" if names else "0"

    verified = case.earned + case.extras
    return f"""<article id="case{index}" aria-label="{escape(title)}">
    <div class="reading">
      <div class="headline"><span>Shift score</span><b>{value}</b></div>
      <div class="story"><h2>{escape(title)}</h2><p>{escape(note)}</p></div>
    </div>
    <dl>
      <div><dt>Jobs worked</dt><dd>{count(case.worked)}</dd></div>
      <div><dt>Verified done</dt><dd>{count(verified)}</dd></div>
      <div><dt>Original plan</dt><dd>{facts.B} min</dd></div>
      <div><dt>Automatic relief</dt><dd>{facts.E} min</dd></div>
      <div><dt>Net expected</dt><dd>{facts.D} min</dd></div>
    </dl>
    <div class="bars">{through}{adherence}</div>
    <div class="deduct"><span>Sequence charge · 60/40</span>
    <b>{facts.O} min ÷ {facts.B} min before relief</b></div>
    <div class="compare">
      <h3>Same work, five policies</h3>
      <p>Throughput / adherence · 60/40 is active. The earlier 80/20 policy and the three trials use minutes after relief for sequence charges.</p>
      <div class="splits">{compare_splits(facts)}</div>
    </div>
    </article>"""


def render():
    choices, panels, styles = {"AB": [], "ABC": []}, [], []
    for index, case in enumerate(CASES):
        facts, result = evaluate(case)
        selected = " checked" if index == 8 else ""
        choices[case.plan].append(
            f'<label><input id="pick{index}" type="radio" name="example"{selected}>'
            f"<span>{escape(case.title)}</span></label>"
        )
        panels.append(panel(index, case, facts, result))
        styles.append(f"main:has(#pick{index}:checked) #case{index} {{display:block}}")
    html = (HERE / "layout.in").read_text(encoding="utf-8")
    for key, parts in (
        ("STYLES", styles),
        ("PAIR", choices["AB"]),
        ("TRIO", choices["ABC"]),
        ("PANELS", panels),
    ):
        html = html.replace(f"@@{key}@@", "\n".join(parts))
    return html


if __name__ == "__main__":
    (HERE / "shift-score.html").write_text(render(), encoding="utf-8")
