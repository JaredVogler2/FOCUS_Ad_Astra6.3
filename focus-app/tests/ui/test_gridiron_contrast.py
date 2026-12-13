"""Measure the on-screen league against its own surfaces and franchise inks."""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.ui.test_shell import _loaded

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "focus/web/static"


def relative_luminance(hex_color: str) -> float:
    def channel(index):
        value = int(hex_color[index : index + 2], 16) / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)


def contrast_ratio(a: str, b: str) -> float:
    low, high = sorted((relative_luminance(a), relative_luminance(b)))
    return (high + 0.05) / (low + 0.05)


def static_report(franchises: list[dict] | None = None) -> dict:
    policy = json.loads((ROOT / "fixtures/policies/gridiron-v1.json").read_text())["values"]
    text = float(policy["gridiron.contrast_min_text"]["value"])
    graphics = float(policy["gridiron.contrast_min_graphics"]["value"])
    css = (STATIC / "css/gridiron.css").read_text()
    field = (STATIC / "js/views/gridiron-field.js").read_text()
    caption = (STATIC / "css/gridiron-field.css").read_text()
    tokens = dict(re.findall(r"--gr-([\w-]+):\s*(#[\da-fA-F]{6});", css))
    pairs, jerseys, failures = [], [], []

    def check(subject, fg, bg, minimum, target=pairs):
        ratio = contrast_ratio(fg, bg)
        target.append(
            {
                "subject": subject,
                "ink": fg,
                "background": bg,
                "minimum": minimum,
                "ratio": round(ratio, 3),
            }
        )
        if ratio < minimum:
            failures.append(f"{subject} {fg} on {bg}: {ratio:.3f} below {minimum}")

    for bg in ("bg", "panel", "raised"):
        for fg in ("ink", "muted", "accent", "steel", "gold", "negative"):
            check(f"{fg} / {bg}", tokens[fg], tokens[bg], text)
        check(f"Boundary / {bg}", tokens["line-strong"], tokens[bg], graphics)
        check(f"Swatch outline / {bg}", tokens["ink"], tokens[bg], graphics)
    check("Accent button", tokens["accent-ink"], tokens["accent"], text)
    check("Aviation blue", tokens["ink"], tokens["aviation-blue"], text)
    for fg in ("ink", "muted", "steel", "accent"):
        check(f"{fg} / hero", tokens[fg], tokens["aviation-navy"], text)

    if franchises is None:
        franchises = json.loads((ROOT / "fixtures/gridiron/demo_league.json").read_text())["franchises"]
    for team in franchises:
        check(
            team["name"] if "name" in team else team["display_name"],
            team.get("ink") or team["ink_hex"],
            team.get("color") or team["color_hex"],
            text,
            jerseys,
        )

    for stripe in ("#215E41", "#276747"):
        for item, color, threshold in [
            ("Field outline", "#E4FFE2", graphics),
            ("Yard numbers", "#D5E9DC", text),
            ("Scrimmage", "#FFDF71", graphics),
            ("First down", "#ECF7B7", graphics),
            ("Ball", "#E2A16C", graphics),
            ("Player outline", "#FFFFFF", graphics),
        ]:
            if color not in field or stripe not in field:
                failures.append(f"Check rendered field colors for {item}")
            check(item, color, stripe, threshold)
    if "#D9EEDC" not in caption or "#09291F" not in caption:
        failures.append("Check rendered caption colors")
    check("Play caption", "#D9EEDC", "#09291F", text)
    if not re.search(r"\.gr-swatch\s*\{[^}]*outline:\s*2px solid var\(--gr-ink\)", css):
        failures.append("Missing two-pixel franchise outline")
    return {"tokens": tokens, "pairs": pairs, "jerseys": jerseys, "failures": failures}


# Probe real :focus-visible styles. Measure field labels against their actual SVG shapes,
# and HTML against each painted ancestor. Inspect generated mobile labels and closed details too.
_RENDERED = r"""
() => {
  const root = document.querySelector('.gridiron');
  if (!root) throw new Error("League view did not load");
  const problems = new Set(), pairs = new Map();
  const rgb = color => (color.match(/[\d.]+/g) || []).map(Number);
  const over = (a, b) => b.map((channel, i)=>channel + (a[i]-channel)*(a[3] ?? 1));
  const pretty = color => '#' + color.map(x=>Math.round(x).toString(16).padStart(2,'0')).join('');
  const name = node => node.localName + (node.getAttribute("class") ? '.' + node.getAttribute("class").replaceAll(' ','.') : '');
  const light = color => {
    const [r,g,b] = color.map(x=>x/255).map(x=>x<=.04045 ? x/12.92 : ((x+.055)/1.055)**2.4);
    return .2126*r + .7152*g + .0722*b;
  };
  const counts = {text:0, boundary:0, focus:0, outline:0};
  function check(node, kind, color, bg, min) {
    const fg = over(rgb(color),bg);
    const [high,low] = [light(fg),light(bg)].sort((a,b)=>b-a);
    const ratio = (high+.05)/(low+.05);
    const key = [kind,pretty(fg),pretty(bg),min].join('/');
    const pair = pairs.get(key) || {ratio:+ratio.toFixed(3),nodes:0};
    pair.nodes++;
    pairs.set(key,pair);
    counts[kind]++;
    if (!Number.isFinite(ratio) || ratio < min) {
      problems.add(name(node) + ' ' + key + ' = ' + ratio.toFixed(3));
    }
  }
  const visibleText = (node,s,bg) => {
    const large = parseFloat(s.fontSize)>=24 || (parseFloat(s.fontSize)>=18.66 && +s.fontWeight>=700);
    const svg = node instanceof SVGElement;
    if (svg && node.closest('.gr-pitch')) {
      // Jersey and end-zone labels are painted after their corresponding circles and rectangles.
      const under = node.previousElementSibling;
      if (under?.matches('circle,rect') && (under.matches('circle') || node.hasAttribute('transform'))) {
        bg = rgb(getComputedStyle(under).fill).slice(0,3);
      } else {
        const x = Number(node.getAttribute('x'));
        const rect = [...node.parentElement.querySelectorAll('rect[width="80"]')].find(r=>
          x >= r.x.baseVal.value && x < r.x.baseVal.value + r.width.baseVal.value);
        if (!rect) problems.add('Missing field background for ' + name(node));
        else bg = rgb(getComputedStyle(rect).fill).slice(0,3);
      }
    }
    check(node,"text",svg ? s.fill : s.color,bg,large ? 3 : 4.5);
  };
  const focusable = [];
  function visit(node,parent) {
    const s = getComputedStyle(node);
    if (s.display==="none" || node.hidden || s.visibility==="hidden" || s.opacity==='0' ||
        node.matches('.sr-only,script,style,title,desc,option') || s.clipPath==='inset(50%)') return;
    const bg = over(rgb(s.backgroundColor),parent);
    if (node.getClientRects().length) {
      if ([...node.childNodes].some(n=>n.nodeType===3 && n.textContent.trim()) ||
          node.matches('input,select,textarea') && node.value) visibleText(node,s,bg);
      for (const pseudo of ['::before','::after']) {
        const layer = getComputedStyle(node,pseudo);
        if (layer.display !== 'none' && !['none','normal','""'].includes(layer.content))
          visibleText(node,layer,over(rgb(layer.backgroundColor),bg));
      }
      if (node.matches('select,button,input,textarea')) {
        if (!parseFloat(s.borderTopWidth)) problems.add(name(node) + ' missing control boundary');
        check(node,'boundary',s.borderTopColor,parent,3);
      }
      if (node.matches('.gr-swatch')) {
        if (s.outlineWidth !== '2px' || s.outlineStyle !== 'solid') problems.add('Missing swatch outline');
        check(node,'outline',s.outlineColor,parent,3);
      }
      if (node.tabIndex>=0 && !node.matches(':disabled')) focusable.push([node,parent,bg]);
    }
    for (const child of node.children) visit(child,bg);
  }
  const active = document.activeElement;
  const disclosures = [...root.querySelectorAll("details:not([open])")];
  for (const item of disclosures) item.open = true;
  visit(root,[255,255,255]);
  for (const [node,parent,bg] of focusable) {
    node.focus({preventScroll:true});
    const s = getComputedStyle(node);
    if (node !== document.activeElement || !parseFloat(s.outlineWidth) || s.outlineStyle==='none') {
      problems.add(name(node) + ' missing focus indicator');
    } else check(node,'focus',s.outlineColor,parseFloat(s.outlineOffset)<0 ? bg : parent,3);
  }
  for (const item of disclosures) item.open = false;
  active?.focus({preventScroll:true});
  if (!counts.text || !counts.focus) problems.add('No visible text or focus indicators');
  if (root.dataset.state==='error') problems.add('Display error');
  return {counts, pairs:Object.fromEntries(pairs),failures:[...problems]};
}
"""


def rendered_report(page) -> dict:
    return page.evaluate(_RENDERED)


def test_gridiron_contrast_tokens_and_jerseys():
    report = static_report()
    assert not report["failures"], report["failures"]
    jerseys = {row["subject"]: row for row in report["jerseys"]}
    assert jerseys["Wing"]["ink"] == "#000000"
    assert round(jerseys["Wing"]["ratio"], 2) == 4.95
    assert jerseys["Flight"]["ink"] == "#FFFFFF"


def test_gridiron_contrast_rendered(page, gridiron_site):
    problems = []
    page.emulate_media(reduced_motion="reduce")
    for view in ("league", "schedule", "standings", "team", "game", "player", "leaders", "about"):
        persona = "gr-player" if view == "player" else "gr-lead"
        response = page.request.post(
            gridiron_site + "/auth/demo-login", form={"persona": persona}, max_redirects=0
        )
        assert response.status == 303
        for layout in ("/dashboard", "/dashboard/classic"):
            key = "gridiron-" + view
            page.goto(gridiron_site + layout + "#" + key)
            section = _loaded(page, key)
            if view == "game":
                assert section.locator(".gr-pitch svg").count() == 1
            if view == "player":
                assert section.locator(".gr-player-rating").count() == 1
            for width in (375, 390, 820, 1280):
                page.set_viewport_size({"width": width, "height": 880})
                audit = rendered_report(page)
                if audit["failures"]:
                    problems.append((view, layout, width, audit["failures"]))
    assert not problems, problems
