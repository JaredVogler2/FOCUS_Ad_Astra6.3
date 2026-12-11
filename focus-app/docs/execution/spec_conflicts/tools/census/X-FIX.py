#!/usr/bin/env python3
"""Census X-FIX: fixtures and test data across the whole specification.

Re-runnable with no arguments from any directory. Spec root from $SC_SPEC
(default the repository root); output directory from $SC_OUT
(default the X-FIX unit directory). Writes occurrences.tsv and candidates.tsv;
prints counts only. Never reads focus-app, sql/ddl or the generated docs/sql pages.
"""
import collections, glob, json, os, re

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-FIX")))
os.makedirs(OUT, exist_ok=True)

INCLUDE = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts/*.md", "docs/reference/*.md",
           "docs/sql/00_SCHEMA_GUIDE.md", "schema/*.yaml", "schema/*.json", "schema/tables/*.yaml",
           "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/*.sql", "fixtures/policies/*.json",
           "fixtures/economics/*", "tools/*", ".github/workflows/*"]
FIXPAGE = "docs/reference/14_SYNTHETIC_FIXTURES.md"


def files():
    out = []
    for pat in INCLUDE:
        for p in sorted(glob.glob(os.path.join(SPEC, pat))):
            rel = os.path.relpath(p, SPEC)
            if os.path.isfile(p) and not rel.startswith("focus-app") and rel not in out:
                out.append(rel)
    return out


def stage_of(rel):
    m = re.match(r"prompts/(\d\d)_", rel)
    return m.group(1) if m else ""


TS = r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?Z"
PATTERNS = [
    # kind, regex, group giving the identity, group giving the value (or None)
    ("SEED", re.compile(r"(?i)(?:--seed|--fleet-seed|optimizer\.seed|\"seed\"|seed\s*[=:]?|seeds:)\s*`?\(?\[?\s*(\d{4,}|0x[0-9a-f]+)"), None, 1),
    ("SEED", re.compile(r"seed(\d{6,})"), None, 1),
    ("CUT", re.compile(r"(?i)(?:--cutoff|cut(?:off)?(?:_utc)?\"?:?|data cut \|?|FixedClock\()\s*`?\"?(" + TS + ")"), None, 1),
    ("SCOPE", re.compile(r"(SITE=[A-Z0-9]+;PROGRAM=[A-Z0-9]+)"), None, 1),
    ("SCOPE", re.compile(r"--scope\s+([A-Z][A-Za-z0-9=;]+)"), None, 1),
    ("FIXTURE", re.compile(r"\b(manufacturing_demo|gridiron_demo|gridiron_[a-z]+_?[a-z]*(?=`)|scale_\d+|rotating_fleets|steering_pair|unpriced_pair|capped_term|ambiguous_term|fleet\d+[a-z]|scale\d+-seed\d+)\b"), 1, None),
    ("BUILDER", re.compile(r"\b(build_[a-z_]*fixture[a-z_]*|build_fleet|build_gridiron_demo\.py|build_economics_rows\.py|economics_seed\.py|load_source_replica\.py|demo-bootstrap|demo-run|focus/data/[a-z_]*fixture[a-z_]*\.py)\b"), 1, None),
    ("BUNDLE", re.compile(r"\b((?:rebuild|shift-fixture|grading-demo|gridiron|example)-v\d+)\b"), 1, None),
    ("PERSON", re.compile(r"\b(DEMO-[A-Z0-9]+-\d+|9\d{6})\b"), 1, None),
    ("ADMIT", re.compile(r"(\d+)\s+admitted(?:,|\s)"), None, 1),
    ("CENSUS", re.compile(r"(\d+)\s+(?:lines|rows)\b(?=.{0,40}(?:1301|census|reconcil))|census (\d+) lines"), None, 1),
    ("JOBLINE", re.compile(r"\b(13\d\d)/([A-Z][A-Z0-9_]*\d)\b"), 2, 1),
]
JOB_LINE = {}   # from the fixture page §5 table
LINE_FACTS = {}


def fixture_page_facts():
    p = os.path.join(SPEC, FIXPAGE)
    for ln in open(p, encoding="utf-8"):
        c = [x.strip() for x in ln.strip().strip("|").split("|")] if ln.startswith("| 13") else None
        if not c:
            continue
        line = c[0]
        if len(c) >= 6 and "$" in ln:
            LINE_FACTS[line] = {"customer": c[1], "model": c[2], "rate": c[3], "unload": c[4], "due": c[5].split()[0]}
        for j in re.findall(r"`([A-Z][A-Z0-9_]*\d)`", c[1] if len(c) > 1 else ""):
            JOB_LINE.setdefault(j, line)


def main():
    fixture_page_facts()
    occ = []
    for rel in files():
        try:
            text = open(os.path.join(SPEC, rel), encoding="utf-8").read()
        except (UnicodeDecodeError, IsADirectoryError):
            continue
        for no, line in enumerate(text.splitlines(), 1):
            for kind, rx, gid, gval in PATTERNS:
                for m in rx.finditer(line):
                    ident = m.group(gid) if gid else kind
                    val = next((g for g in ([m.group(gval)] if gval else []) + list(m.groups()) if g), "") if gval else ""
                    if kind == "SEED" and "seed" in line.lower() and re.search(r"gridiron|game_seed|SplitMix|calibrat", line, re.I):
                        ident = "SEED(gridiron)"
                    occ.append([kind, ident, val, rel, str(no), stage_of(rel), line.strip()[:300]])
            # aircraft line facts: a demo line number with dates or a dollar rate on the same line
            for m in re.finditer(r"\b(130[1-6])\b", line):
                dates = re.findall(r"20\d\d-\d\d-\d\d(?:T\d\d:\d\dZ?)?", line)
                rates = re.findall(r"\$[\d,]+\.\d\d", line)
                if dates or rates:
                    occ.append(["LINEFACT", m.group(1), ";".join(dates + rates), rel, str(no), stage_of(rel), line.strip()[:300]])
            # team sizes / caps
            for m in re.finditer(r"\b(PROD-A|PROD-B|QA-1)\b[^|.]{0,40}?(\d+)\s+(members|people)", line):
                occ.append(["TEAMSIZE", m.group(1), m.group(2), rel, str(no), stage_of(rel), line.strip()[:300]])
    with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as f:
        f.write("kind\tidentity\tvalue\tfile\tline\tstage\ttext\n")
        for o in occ:
            f.write("\t".join(x.replace("\t", " ") for x in o) + "\n")

    # ---------------- candidates ----------------
    cands = []
    by = collections.defaultdict(list)
    for o in occ:
        by[(o[0], o[1])].append(o)
    page_names = {o[1] for o in occ if o[0] == "FIXTURE" and o[3] == FIXPAGE}
    for (kind, ident), rows in by.items():
        vals = collections.Counter(r[2] for r in rows if r[2])
        if kind in ("SEED", "CUT", "SCOPE", "ADMIT", "CENSUS", "TEAMSIZE") and len(vals) > 1:
            cands.append((len(vals), kind, ident, "different values: " + ", ".join(f"{v}x{n}" for v, n in vals.most_common()), rows))
        if kind == "FIXTURE" and ident not in page_names:
            cands.append((1, kind, ident, f"fixture name used but not on {FIXPAGE}", rows))
        if kind == "BUILDER":
            stages = set()
            for r in rows:
                stages |= set(re.findall(r"stage[- ]?(\d\d)", r[6]))
                if r[5] and r[6].startswith("| `") and ident in r[6].split("|")[1]:
                    stages.add(r[5] + "(deliverable)")
            defined = [s for s in stages if s.endswith("(deliverable)")]
            if len(stages) > 1 or not defined:
                cands.append((len(stages) + (0 if defined else 1), kind, ident,
                              "attributed stages: " + (", ".join(sorted(stages)) or "none") + ("" if defined else "; in no prompt deliverables table"), rows))
        if kind == "JOBLINE":
            bad = [r for r in rows if ident in JOB_LINE and r[2] != JOB_LINE[ident]]
            if bad:
                cands.append((2, kind, ident, f"fixture page puts {ident} on line {JOB_LINE[ident]}", bad))
        if kind == "BUNDLE":
            fn = os.path.join(SPEC, "fixtures/policies", ident + ".json")
            if not os.path.exists(fn) and ident != "example-v1":
                cands.append((1, kind, ident, "bundle named but no fixtures/policies file", rows))
        if kind == "LINEFACT" and ident in LINE_FACTS:
            exp = LINE_FACTS[ident]
            bad = []
            for r in rows:
                if r[3] == FIXPAGE:
                    continue
                for d in r[2].split(";"):
                    if d.startswith("$") and d != exp["rate"]:
                        bad.append(r); break
                    if re.match(r"\d{4}-\d\d-\d\dT", d) and d.startswith("2026-1") and d[:10] > "2026-10-30" and \
                            d.rstrip("Z")[:16] != exp["due"].strip("`").rstrip("Z")[:16] and "due" in r[6].lower():
                        bad.append(r); break
            if bad:
                cands.append((2, kind, ident, f"fixture page: rate {exp['rate']} unload {exp['unload']} due {exp['due']}", bad))
    cands.sort(key=lambda c: (-c[0], c[1], c[2]))
    with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as f:
        f.write("group\tdivergence\tkind\tidentity\twhy\tfile\tline\ttext\n")
        for i, (d, kind, ident, why, rows) in enumerate(cands, 1):
            for r in rows:
                f.write("\t".join([f"G{i:03d}", str(d), kind, ident, why, r[3], r[4], r[6][:200]]) + "\n")
    print(f"X-FIX census: files={len(files())} occurrences={len(occ)} distinct={len(by)} candidate_groups={len(cands)}")


if __name__ == "__main__":
    main()
