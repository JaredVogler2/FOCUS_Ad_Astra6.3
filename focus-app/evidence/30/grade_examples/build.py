"""Render an offline explorer from D-27 results. No client-side score calculation."""

from datetime import UTC, datetime
from fractions import Fraction
from html import escape
from pathlib import Path

from focus.contracts.events import OffplanFact, OosFact, UnitFact
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance import score
from focus.policy import load_policy

from ..weights_next.comparison import POLICIES

HERE = Path(__file__).resolve().parent
POLICY = load_policy(HERE.parents[2], "grading-demo-v1")
GOAL = digest_id("GOAL", "grade-examples")
SHIFT = "DEMO:2026-10-26:S1"
EFFORT = Fraction(100)
CASES = (
    (
        "Both planned",
        "AB",
        "",
        "",
        False,
        "Both planned jobs were verified. The team earned full credit on both measures.",
    ),
    (
        "One replacement",
        "A",
        "C",
        "",
        False,
        "C replaces B in the output total. Only A counts toward the plan, so adherence falls to half.",
    ),
    (
        "Only extras",
        "",
        "CD",
        "",
        False,
        "C and D fill the output target. Neither was on the plan, so the team earns no adherence points.",
    ),
    (
        "One job only",
        "A",
        "",
        "",
        False,
        "The team completed A and received no relief for B. Both measures fall to half.",
    ),
    (
        "Approved relief",
        "A",
        "",
        "B",
        False,
        "A reviewer excused B. The record keeps the miss, and A now covers all 100 expected minutes.",
    ),
    (
        "Out of sequence",
        "AB",
        "",
        "",
        True,
        (
            "The team chose to start B out of sequence. Both jobs count as completed. "
            "The one charge on B equals 10 standard minutes, or five points on this plan."
        ),
    ),
    (
        "All excused",
        "",
        "",
        "AB",
        False,
        "A reviewer excused both jobs. With zero minutes left to assess, this shift has no grade.",
    ),
)


def phase(name):
    return PhaseKey(JobKey("DEMO", "787", 1001, name, None, None, None, None), "WORK", 0)


def evaluate(case):
    _, done, extras, relief, sequence, _ = case
    units = [
        UnitFact(
            GOAL,
            digest_id("UNIT", (GOAL, name)),
            "EARNED" if name in done else "MISSED",
            EFFORT,
            (),
            approved=name in relief,
        )
        for name in "AB"
    ]
    extra = [
        OffplanFact(digest_id("EVT", name), phase(name), "PROD", SHIFT, EFFORT, (), True)
        for name in extras
    ]
    violations = []
    if sequence:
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
    return f"{float(value):.0%}"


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
            f'<div{active}><span>{key}</span><strong>{number}</strong><small>{band}</small></div>'
        )
    return "".join(cells)


def panel(index, case, facts, result):
    title, done, extras, _, _, note = case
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
    outcome = " + ".join(done + extras) or "None"
    return f"""<article id="case{index}" aria-label="{escape(title)}">
    <div class="reading">
      <div class="headline"><span>Shift score</span><b>{value}</b></div>
      <div class="story"><h2>{escape(title)}</h2><p>{escape(note)}</p></div>
    </div>
    <dl>
      <div><dt>Jobs done</dt><dd>{outcome}</dd></div>
      <div><dt>Original plan</dt><dd>{facts.B} min</dd></div>
      <div><dt>Relief</dt><dd>{facts.E} min</dd></div>
      <div><dt>Net expected</dt><dd>{facts.D} min</dd></div>
    </dl>
    <div class="bars">{through}{adherence}</div>
    <div class="deduct"><span>Sequence charge</span><b>{facts.O} standard minutes</b></div>
    <div class="compare">
      <h3>Same work, five weight splits</h3>
      <p>Throughput / adherence · 80/20 is the current demonstration.</p>
      <div class="splits">{compare_splits(facts)}</div>
    </div>
    </article>"""


def render():
    choices, panels, styles = [], [], []
    for index, case in enumerate(CASES):
        facts, result = evaluate(case)
        selected = " checked" if index == 1 else ""
        choices.append(
            f'<label><input id="pick{index}" type="radio" name="example"{selected}>'
            f"<span>{escape(case[0])}</span></label>"
        )
        panels.append(panel(index, case, facts, result))
        styles.append(f"main:has(#pick{index}:checked) #case{index} {{display:block}}")
    html = (HERE / "layout.in").read_text(encoding="utf-8")
    for key, parts in (("STYLES", styles), ("CHOICES", choices), ("PANELS", panels)):
        html = html.replace(f"@@{key}@@", "\n".join(parts))
    return html


if __name__ == "__main__":
    (HERE / "shift-score.html").write_text(render(), encoding="utf-8")
