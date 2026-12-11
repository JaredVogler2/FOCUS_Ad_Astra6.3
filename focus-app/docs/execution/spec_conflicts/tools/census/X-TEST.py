#!/usr/bin/env python3
"""Census X-TEST: tests, gates and evidence conventions across the whole specification.

Re-runnable with no arguments from any directory. Spec root from $SC_SPEC
(default the repository root). Writes occurrences.tsv and candidates.tsv
into $SC_OUT (default spec_conflicts/units/X-TEST).
Never reads focus-app/, sql/ddl/ or the generated docs/sql/01..14 + INDEX.md.
Prints only counts.
"""
import collections
import json
import os
import re
import sys
from pathlib import Path

SPEC = Path(os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", ".."))))
OUT = Path(os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-TEST"))))
OUT.mkdir(parents=True, exist_ok=True)


def spec_files():
    pats = ["AGENTS.md", "README.md", "CLAUDE.md", "prompts/*.md", "docs/reference/*.md",
            "docs/sql/00_SCHEMA_GUIDE.md", "schema/**/*.yaml", "schema/**/*.json",
            "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/*", "fixtures/policies/*.json",
            "fixtures/economics/*", "tools/*", ".github/**/*.yml"]
    seen = set()
    for p in pats:
        for f in sorted(SPEC.glob(p)):
            rel = f.relative_to(SPEC).as_posix()
            if f.is_file() and rel not in seen and not rel.startswith(("focus-app/", "sql/ddl/")):
                seen.add(rel)
                yield rel, f


def split_cells(line):
    if not line.startswith("|"):
        return []
    cells, cur, tick = [], "", False
    prev = ""
    for ch in line.strip()[1:]:
        if ch == "`":
            tick = not tick
        if ch == "|" and not tick and prev != "\\":
            cells.append(cur.strip()); cur = ""
        else:
            cur += ch
        prev = ch
    return cells


def stage_of(rel):
    m = re.match(r"prompts/(\d\d)_", rel)
    return m.group(1) if m else ""


occ = []  # (kind, identity, attrs, file, line, section, text)


def add(kind, ident, attrs, rel, ln, sec, text):
    occ.append((kind, ident, attrs, rel, ln, sec, text.strip()[:300]))


RX = {
    "TEST_FILE": re.compile(r"(?<![\w/])((?:tests|tools)/[\w/{}.,-]*?test[\w]*\.py|test_\w+\.py)"),
    "TEST_REF": re.compile(r"((?:tests/[\w/]+\.py|test_\w+\.py))?::(test_\w+)"),
    "MARKER": [re.compile(r"pytest\.mark\.(\w+)"), re.compile(r"(?<![\w-])-m\s+\"?(?!focus|pytest|venv|tools|json|X\b)(\w+)"),
               re.compile(r"marke[rd]\s+`(\w+)`"), re.compile(r"marker\s+`(\w+)`")],
    "CLI": re.compile(r"focus\.cli\s+([a-z][\w-]*)([^`|;&\n]*)"),
    "TOOL": re.compile(r"(?<![\w/])tools/[\w/.-]+?\.(?:py|sh)\b"),
    "EVIDENCE": re.compile(r"(?<![\w/])evidence/[\w<>{}*./-]*[\w>*}/]"),
    "REGFILE": re.compile(r"\b(STATUS\.json|PROGRESS\.md|DECISIONS\.md|ROOTS\.md|BUILD_PLAN\.md|OWNER_REQUIREMENTS\.md|SELF_CHECK\.md|TRACEABILITY\.md|ACCEPTANCE\.md)\b"),
    "CIJOB": re.compile(r"CI job\s+`([\w-]+)`|`([\w-]+)` (?:CI|service) job\b|(?:verification|CI) jobs? `([\w-]+)`"),
    "SQLTEST": re.compile(r"(?<![\w/])(?:sql/tests/)?(\d\d_[a-z_]+_test\.sql)"),
    "GATE_RANGE": re.compile(r"\b(LG|OPT)-(\d\d)\s*(?:…|\.\.\.|–|-|to)\s*(?:LG|OPT)-(\d\d)"),
}
STATUSES = ["not_started", "in_progress", "implemented", "fixture_verified", "live_verified", "blocked_live"]
STATUS_RX = re.compile(r"\b(" + "|".join(STATUSES) + r")\b")
CASE_RX = re.compile(r"\bA(\d{2,3})\b")
CASE_RANGE_RX = re.compile(r"\bA(\d{2,3})\s*[–-]\s*A(\d{2,3})\b")


def expand_cases(text):
    s = set(int(x) for x in CASE_RX.findall(text))
    for a, b in CASE_RANGE_RX.findall(text):
        a, b = int(a), int(b)
        if b - a < 60:
            s.update(range(a, b + 1))
    return s


# per-prompt structures
header_cases = {}          # stage -> set of case ints
section9_cases = collections.defaultdict(lambda: collections.defaultdict(list))  # stage -> case -> [(line, test)]
section9_tests = []        # (stage, file, name, rel, ln)
section4_testfiles = collections.defaultdict(set)  # testfile -> set(stage)
produce_reg = collections.defaultdict(set)         # regfile -> set(stage) producing
catalog_stage = {}         # case -> (stages set, ln, text)
register31 = {}            # case -> (stages set, ln, text)
cli_catalog = {}           # command -> (options set, ln)
ci_jobs_ref = {}           # name -> ln in 10 §7.1

texts = {}
for rel, f in spec_files():
    try:
        t = f.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue
    texts[rel] = t.splitlines()

for rel, lines in texts.items():
    st = stage_of(rel)
    sec = ""
    in_header = st != ""
    header_buf = []
    last_tfile = None
    in_code = False
    for i, line in enumerate(lines, 1):
        if line.startswith("```"):
            in_code = not in_code
        m = re.match(r"^(#{2,3})\s+(\d+(?:\.\d+)?)?\.?\s*(.*)", line)
        if m and not in_code:
            sec = (m.group(2) or m.group(3)[:30]).strip()
            last_tfile = None
        if in_header:
            if line.startswith(">"):
                header_buf.append((i, line))
            elif header_buf:
                in_header = False
                htxt = " ".join(l.lstrip("> ") for _, l in header_buf)
                hm = re.search(r"Acceptance cases:?\**\s*(.*)", htxt)
                header_cases[st] = expand_cases(hm.group(1)) if hm else set()
                pm = re.search(r"Produces:?\**(.*?)(Requirement IDs|$)", htxt)
                if pm:
                    for r in RX["REGFILE"].findall(pm.group(1)):
                        produce_reg[r].add(st)
                        add("REGFILE_PRODUCED", r, f"stage={st};where=header", rel, header_buf[0][0], "header", pm.group(1)[:200])
                    for tf in RX["TEST_FILE"].findall(pm.group(1)):
                        section4_testfiles[tf].add(st)
                for tf in []:
                    pass
        # catalog
        if rel == "docs/reference/13_ACCEPTANCE_CATALOG.md":
            cm = re.match(r"- \*\*A(\d+) · ([^*]+)\*\*", line)
            if cm:
                stages = set(re.findall(r"\b(\d\d)\b", re.sub(r"\(.*?\)", "", cm.group(2))))
                catalog_stage[int(cm.group(1))] = (stages, i, line)
                add("CASE_CATALOG", f"A{int(cm.group(1)):02d}", "stages=" + ",".join(sorted(stages)), rel, i, sec, line)
        if rel == "prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md" and sec == "6.6":
            rm = re.match(r"\| A(\d+) \| ([^|]+)\|", line)
            if rm:
                stages = set(re.findall(r"\b(\d\d)\b", re.sub(r"\(.*?\)", "", rm.group(2))))
                register31[int(rm.group(1))] = (stages, i, line)
                add("CASE_REGISTER31", f"A{int(rm.group(1)):02d}", "stages=" + ",".join(sorted(stages)), rel, i, sec, line)
        if rel == "docs/reference/10_PIPELINE_AND_OPERATIONS.md":
            if sec == "6":
                cells = split_cells(line)
                cm = re.match(r"`([\w-]+)`(?:, `([\w-]+)`)?$", cells[0]) if cells else None
                if cm and len(cells) > 1:
                    opts = set(re.findall(r"--[\w-]+", cells[1]))
                    for c in filter(None, (cm.group(1), cm.group(2))):
                        cli_catalog[c] = (opts, i)
                        add("CLI_CATALOG", c, "opts=" + ",".join(sorted(opts)), rel, i, sec, line)
            if sec == "7.1":
                jm = re.match(r"\| `([\w-]+)` \|", line)
                if jm:
                    ci_jobs_ref[jm.group(1)] = i
                    add("CIJOB_DEF", jm.group(1), "", rel, i, sec, line)
        # section 4 and 9 of prompts
        if st and sec == "4":
            for tf in RX["TEST_FILE"].findall(line):
                section4_testfiles[tf].add(st)
                add("TEST_FILE_CREATED", tf, f"stage={st};sec=4", rel, i, sec, line)
            for r in RX["REGFILE"].findall(line):
                produce_reg[r].add(st)
                add("REGFILE_PRODUCED", r, f"stage={st};where=sec4", rel, i, sec, line)
        if st and sec == "9":
            row = re.match(r"\|\s*(.*?)\s*\|(.*)\|\s*([^|]*)\|\s*$", line)
            bullet = re.match(r"\s*[-*]\s+\*?\*?`([^`]+)`", line)
            cell = None
            if row and not line.startswith("| ---") and not row.group(1).startswith("Test"):
                cell = row.group(1)
                casecell = row.group(3)
            elif bullet:
                cell = bullet.group(1)
                casecell = line
            if cell is not None:
                fm = re.search(r"((?:tests|tools)/[\w/]+\.py|test_\w+\.py)", cell)
                nm = re.search(r"::(test_\w+)|`(test_\w+)`|^(test_\w+)", cell)
                if fm:
                    last_tfile = fm.group(1)
                    section4_testfiles[last_tfile].add(st)
                    add("TEST_FILE_CREATED", last_tfile, f"stage={st};sec=9", rel, i, sec, line)
                name = None
                if nm:
                    name = next(g for g in nm.groups() if g)
                elif re.match(r"`?(test_\w+)", cell):
                    name = re.match(r"`?(test_\w+)", cell).group(1)
                if name:
                    section9_tests.append((st, last_tfile if (fm or "::" in cell) else (fm.group(1) if fm else None), name, rel, i))
                    add("TEST_DEFINED", name, f"stage={st};file={last_tfile if (fm or '::' in cell) else ''}", rel, i, sec, line)
                for c in expand_cases(casecell):
                    section9_cases[st][c].append((i, name))
        # generic extractions on every file
        for m2 in RX["TEST_REF"].finditer(line):
            if not (st and sec == "9"):
                add("TEST_CITED", m2.group(2), f"file={m2.group(1) or ''};stage={st}", rel, i, sec, line)
        for rx in RX["MARKER"]:
            for mk in rx.findall(line):
                add("MARKER", mk, f"stage={st}", rel, i, sec, line)
        for m2 in RX["CLI"].finditer(line):
            opts = sorted(set(re.findall(r"--[\w-]+", m2.group(2))))
            add("CLI_USE", m2.group(1), "opts=" + ",".join(opts) + f";stage={st};sec={sec}", rel, i, sec, line)
        for tl in RX["TOOL"].findall(line):
            add("TOOL", tl, f"stage={st};sec={sec}", rel, i, sec, line)
        for ev in RX["EVIDENCE"].findall(line):
            add("EVIDENCE", ev, f"stage={st};sec={sec}", rel, i, sec, line)
        for r in RX["REGFILE"].findall(line):
            add("REGFILE", r, f"stage={st};sec={sec}", rel, i, sec, line)
        for g in RX["CIJOB"].findall(line):
            nm_ = next((x for x in g if x), None)
            if nm_:
                add("CIJOB", nm_, f"stage={st}", rel, i, sec, line)
        if not rel.startswith("sql/") and not rel.startswith("tools/"):
            for sq in RX["SQLTEST"].findall(line):
                add("SQLTEST", sq, f"stage={st}", rel, i, sec, line)
        sts = STATUS_RX.findall(line)
        if len(set(sts)) >= 3:
            add("STATUS_SET", "STATUS.json statuses", "set=" + "|".join(dict.fromkeys(sts)), rel, i, sec, line)
        for kind, a, b in RX["GATE_RANGE"].findall(line):
            add("GATE_RANGE", kind, f"{a}-{b}", rel, i, sec, line)
        for gid in re.findall(r"\b((?:LG|OPT)-\d\d)\b", line):
            add("GATE_ID", gid, f"stage={st}", rel, i, sec, line)

# ---------------- candidates ----------------
cands = []  # (group, score, identity, detail, places)


def places_of(kind, ident=None, pred=None):
    return [o for o in occ if o[0] == kind and (ident is None or o[1] == ident) and (pred is None or pred(o))]


# 1 test file created by two stages
for tf, sts in section4_testfiles.items():
    base = tf.split("/")[-1]
    allst = set(sts)
    for tf2, s2 in section4_testfiles.items():
        if tf2 != tf and tf2.split("/")[-1] == base:
            allst |= s2
    if len(allst) >= 2:
        pl = [o for o in occ if o[0] == "TEST_FILE_CREATED" and o[1].split("/")[-1] == base]
        cands.append(("TEST_FILE_TWO_CREATORS", len(allst), base, "stages=" + ",".join(sorted(allst)), pl))

# 1b same basename with different directories
bybase = collections.defaultdict(set)
for o in occ:
    if o[0] in ("TEST_FILE_CREATED",) and "/" in o[1]:
        bybase[o[1].split("/")[-1]].add(o[1])
for b, paths in bybase.items():
    if len(paths) > 1:
        cands.append(("TEST_FILE_PATH_DIVERGES", len(paths), b, "paths=" + ",".join(sorted(paths)),
                      [o for o in occ if o[0] == "TEST_FILE_CREATED" and o[1].split("/")[-1] == b]))

# 2 test names cited that the owning prompt does not define
defined = collections.defaultdict(set)
for st, tf, name, rel, ln in section9_tests:
    defined[name].add((st, (tf or "").split("/")[-1]))
for o in occ:
    if o[0] == "TEST_CITED":
        name = o[1]
        f = dict(x.split("=", 1) for x in o[2].split(";"))["file"].split("/")[-1]
        if name not in defined:
            cands.append(("TEST_CITED_NOT_DEFINED", 2, name, f"file={f}", [o]))
        elif f and not any(df == f or df == "" for _, df in defined[name]):
            cands.append(("TEST_CITED_OTHER_FILE", 1, name, f"cited file={f}; defined in {sorted(defined[name])}", [o]))
# duplicate test names defined in two stages
for name, s in defined.items():
    stg = {x[0] for x in s}
    if len(stg) > 1:
        cands.append(("TEST_NAME_TWO_STAGES", len(stg), name, str(sorted(s)),
                      [o for o in occ if o[0] == "TEST_DEFINED" and o[1] == name]))

# 3 markers
mk = collections.defaultdict(list)
for o in places_of("MARKER"):
    mk[o[1]].append(o)
if len(mk) > 1:
    sqlish = {k: v for k, v in mk.items() if "sql" in k}
    if len(sqlish) > 1:
        pl = [o for v in sqlish.values() for o in v]
        cands.append(("MARKER_NAME_DIVERGES", len(sqlish), "SQL Server test marker", "names=" + ",".join(sorted(sqlish)), pl))
reg_mentions = [ (rel, i) for rel, lines in texts.items() for i, l in enumerate(lines, 1)
                 if re.search(r"markers\s*=|register(?:ed|s)? (?:the )?markers?|\[tool\.pytest", l)]
for k, v in mk.items():
    if not reg_mentions:
        cands.append(("MARKER_NEVER_REGISTERED", 1, k, f"uses={len(v)}", v[:6]))

# 4 CLI commands/options vs catalog
for o in places_of("CLI_USE"):
    attrs = dict(x.split("=", 1) for x in o[2].split(";"))
    cmd = o[1]
    if o[3] == "docs/reference/10_PIPELINE_AND_OPERATIONS.md" and attrs.get("sec") == "6":
        continue
    if cmd not in cli_catalog:
        cands.append(("CLI_COMMAND_NOT_IN_CATALOG", 2, cmd, "", [o]))
        continue
    extra = [x for x in attrs["opts"].split(",") if x and x not in cli_catalog[cmd][0]]
    if extra:
        cands.append(("CLI_OPTION_NOT_IN_CATALOG", 1, f"{cmd} {' '.join(extra)}", f"catalog line {cli_catalog[cmd][1]}", [o]))

# 5 tools used but neither in spec tools/ nor produced by a prompt
existing = {p.relative_to(SPEC).as_posix() for p in (SPEC / "tools").glob("*")}
produced_tools = set()
for o in places_of("TOOL"):
    attrs = dict(x.split("=", 1) for x in o[2].split(";"))
    if attrs.get("sec") in ("4", "header") or o[6].startswith(">"):
        produced_tools.add(o[1])
for rel, lines in texts.items():
    st = stage_of(rel)
    if st:
        hdr = " ".join(l for l in lines[:8] if l.startswith(">"))
        produced_tools.update(RX["TOOL"].findall(hdr))
tool_groups = collections.defaultdict(list)
for o in places_of("TOOL"):
    tool_groups[o[1]].append(o)
for t, pl in tool_groups.items():
    if t not in existing and t not in produced_tools and not t.startswith("tools/scoring_lab/"):
        cands.append(("TOOL_NOT_CREATED", len(pl), t, "used but no stage produces it in its header or section 4", pl[:8]))

# 6 case stage mismatches
for c, (cst, ln, txt) in sorted(catalog_stage.items()):
    if c in register31:
        rst = register31[c][0]
        if rst != cst:
            cands.append(("CASE_STAGE_CATALOG_VS_REGISTER31", 3, f"A{c:02d}", f"catalog={sorted(cst)} register={sorted(rst)}",
                          places_of("CASE_CATALOG", f"A{c:02d}") + places_of("CASE_REGISTER31", f"A{c:02d}")))
    elif c not in register31:
        cands.append(("CASE_MISSING_FROM_REGISTER31", 1, f"A{c:02d}", f"catalog={sorted(cst)}", places_of("CASE_CATALOG", f"A{c:02d}")))
    hdr_st = {s for s, cs in header_cases.items() if c in cs}
    s9_st = {s for s, cs in section9_cases.items() if c in cs}
    owned = hdr_st | s9_st
    missing = {s for s in cst if s not in owned and s != "31"}
    extra_hdr = {s for s in hdr_st if s not in cst and s != "31"}
    if missing:
        cands.append(("CASE_CATALOG_STAGE_NOT_CLAIMED", 1, f"A{c:02d}", f"catalog={sorted(cst)} header={sorted(hdr_st)} sec9={sorted(s9_st)} missing={sorted(missing)}",
                      places_of("CASE_CATALOG", f"A{c:02d}")))
    if extra_hdr:
        cands.append(("CASE_HEADER_STAGE_NOT_IN_CATALOG", 1, f"A{c:02d}", f"catalog={sorted(cst)} header={sorted(hdr_st)}",
                      places_of("CASE_CATALOG", f"A{c:02d}")))
tested_anywhere = {c for d in section9_cases.values() for c in d}
for c, (cst, ln, txt) in sorted(catalog_stage.items()):
    if c not in tested_anywhere:
        cands.append(("CASE_NO_TEST_IN_ANY_PROMPT", 2, f"A{c:02d}", f"catalog={sorted(cst)} header={sorted(s for s, cs in header_cases.items() if c in cs)}",
                      places_of("CASE_CATALOG", f"A{c:02d}") + places_of("CASE_REGISTER31", f"A{c:02d}")))
for c in register31:
    if c not in catalog_stage:
        cands.append(("CASE_IN_REGISTER31_NOT_IN_CATALOG", 2, f"A{c:02d}", "", places_of("CASE_REGISTER31", f"A{c:02d}")))
allcited = set()
for s, cs in list(header_cases.items()) + [(s, set(d)) for s, d in section9_cases.items()]:
    for c in cs:
        if c not in catalog_stage:
            cands.append(("CASE_CITED_NOT_IN_CATALOG", 2, f"A{c:02d}", f"stage {s}", []))

# 7 evidence path of another stage
for o in places_of("EVIDENCE"):
    st = dict(x.split("=", 1) for x in o[2].split(";"))["stage"]
    m = re.match(r"evidence/(\d\d)\b", o[1])
    if st and m and m.group(1) != st and st != "31":
        cands.append(("EVIDENCE_OTHER_STAGE", 1, o[1], f"in stage {st}", [o]))

# 8 status sets
sets = collections.defaultdict(list)
for o in places_of("STATUS_SET"):
    sets[o[2]].append(o)
if len(sets) > 1:
    cands.append(("STATUS_SET_DIVERGES", len(sets), "stage statuses", " / ".join(sets), [o for v in sets.values() for o in v]))

# 9 CI job names not in 10 §7.1
for o in places_of("CIJOB"):
    if o[1] not in ci_jobs_ref:
        cands.append(("CIJOB_NOT_IN_10_7_1", 2, o[1], f"known={sorted(ci_jobs_ref)}", [o]))

# 10 gate ranges vs gate ids defined
gate_defs = {o[1] for o in places_of("GATE_ID")}
maxid = collections.defaultdict(int)
for g in gate_defs:
    k, n = g.split("-")
    maxid[k] = max(maxid[k], int(n))
for o in places_of("GATE_RANGE"):
    a, b = o[2].split("-")
    if int(b) != maxid[o[1]] and int(a) == 1:
        cands.append(("GATE_RANGE_STALE", 2, f"{o[1]}-01..{b}", f"highest {o[1]} id used anywhere = {maxid[o[1]]:02d}", [o]))

# 11 register file produced by several stages
for r, sts in produce_reg.items():
    if len(sts) > 1:
        cands.append(("REGFILE_TWO_PRODUCERS", len(sts), r, "stages=" + ",".join(sorted(sts)), places_of("REGFILE_PRODUCED", r)))

# 12 sql test files referenced but not present in sql/tests
existing_sql = {p.name for p in (SPEC / "sql/tests").glob("*.sql")}
sqlg = collections.defaultdict(list)
for o in places_of("SQLTEST"):
    sqlg[o[1]].append(o)
for n, pl in sqlg.items():
    if n not in existing_sql:
        cands.append(("SQL_TEST_FILE_ABSENT", len(pl), n, f"present={len(existing_sql)} files", pl))

# 13 stage needs: prompts/README table vs prompt header
def expand_stages(txt):
    out = set()
    for a, b in re.findall(r"\b(\d\d)\s*[–-]\s*(\d\d)\b", txt):
        out.update(f"{n:02d}" for n in range(int(a), int(b) + 1))
    txt2 = re.sub(r"\b\d\d\s*[–-]\s*\d\d\b", "", txt)
    out.update(re.findall(r"\b(\d\d)\b", txt2))
    return out
readme_needs = {}
for i, line in enumerate(texts.get("prompts/README.md", []), 1):
    m = re.match(r"\|\s*(\d\d)\s*\|.*\|\s*([^|]*)\|\s*$", line)
    if m:
        nd = m.group(2).strip()
        readme_needs[m.group(1)] = (set(range(0)) if nd in ("—", "") else expand_stages(nd) if nd != "all" else {"all"}, i, line)
        add("NEEDS_README", m.group(1), "needs=" + nd, "prompts/README.md", i, "stages", line)
for rel, lines in texts.items():
    st = stage_of(rel)
    if not st:
        continue
    hdr = " ".join(l.lstrip("> ") for l in lines[:10] if l.startswith(">"))
    m = re.search(r"Needs:?\**\s*(.*?)\s*·\s*\**Produces", hdr)
    if m:
        nd = re.sub(r"\([^)]*\)", "", m.group(1))
        hs = expand_stages(nd) if "all" not in nd else {"all"}
        add("NEEDS_HEADER", st, "needs=" + ",".join(sorted(hs)), rel, 3, "header", m.group(1)[:200])
        if st in readme_needs and readme_needs[st][0] != hs and not ("all" in hs and "all" in readme_needs[st][0]):
            cands.append(("NEEDS_README_VS_HEADER", 2, st, f"readme={sorted(readme_needs[st][0])} header={sorted(hs)}",
                          [o for o in occ if o[0] in ("NEEDS_README", "NEEDS_HEADER") and o[1] == st]))

# write
with open(OUT / "occurrences.tsv", "w", encoding="utf-8") as fh:
    fh.write("kind\tidentity\tattrs\tfile\tline\tsection\ttext\n")
    for o in occ:
        fh.write("\t".join(str(x).replace("\t", " ") for x in o) + "\n")
grouped = collections.defaultdict(list)
for c in cands:
    grouped[(c[0], c[2])].append(c)
order = sorted(grouped.items(), key=lambda kv: (-max(c[1] for c in kv[1]), kv[0]))
with open(OUT / "candidates.tsv", "w", encoding="utf-8") as fh:
    fh.write("group\tidentity\tdivergence\tdetail\tfile\tline\ttext\n")
    for (g, ident), cs in order:
        for c in cs:
            if not c[4]:
                fh.write(f"{g}\t{ident}\t{c[1]}\t{c[3]}\t\t\t\n")
            for o in c[4]:
                fh.write(f"{g}\t{ident}\t{c[1]}\t{c[3]}\t{o[3]}\t{o[4]}\t{o[6]}\n")
kinds = collections.Counter(o[0] for o in occ)
print(f"files={len(texts)} occurrences={len(occ)} distinct={len({(o[0], o[1]) for o in occ})} "
      f"candidate_groups={len(grouped)}")
print("by kind: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
print("candidate groups by type: " + ", ".join(f"{k}={v}" for k, v in sorted(collections.Counter(g for g, _ in grouped).items())))
