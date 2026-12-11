#!/usr/bin/env python3
"""Census X-ACC: requirement ids (C01..C70) and acceptance cases (A01..A250) across the specification.

Re-runnable with no arguments from any directory. Spec root from $SC_SPEC
(default the repository root). Output directory from $SC_OUT
(default spec_conflicts/units/X-ACC).
Writes occurrences.tsv and candidates.tsv; prints counts only.

Sources of stage assignments compared:
  catalog   docs/reference/13_ACCEPTANCE_CATALOG.md  (Part 1 register rows, Part 2 case bullets)
  header    each prompt's header blockquote (Needs / Requirement IDs / Acceptance cases)
  tests     each prompt's section 9 (tests to write)
  body      any other line of a prompt
  p31       prompts/31 section 6.6 case register table
  readme    prompts/README.md stage table (Needs column)
  other     every other spec file (reference pages, schema, sql, tools, fixtures)
"""
import os, re, glob, collections

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-ACC")))
os.makedirs(OUT, exist_ok=True)

INCLUDE = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts/*.md", "docs/reference/*.md",
           "docs/sql/00_SCHEMA_GUIDE.md", "schema/*.yaml", "schema/*.json", "schema/tables/*.yaml",
           "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/*.sql", "sql/seed/**/*",
           "fixtures/policies/*.json", "fixtures/economics/*", "tools/*", "tools/**/*",
           ".github/**/*"]
CATALOG = "docs/reference/13_ACCEPTANCE_CATALOG.md"
README = "prompts/README.md"
P31 = "prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md"

DASH = "–—-"
ID = r"(?<![A-Za-z0-9_\-./])([AC])(\d{2,3})(?![A-Za-z0-9_])"
RANGE = re.compile(r"(?<![A-Za-z0-9_\-./])([AC])(\d{2,3})\s*[" + DASH + r"]\s*\1?(\d{2,3})(?![A-Za-z0-9_])")
TOKEN = re.compile(ID)
SLASHPAIR = re.compile(r"(?<![A-Za-z0-9_\-./])([AC])(\d{2,3})/([AC])(\d{2,3})(?![A-Za-z0-9_])")


def files():
    seen = []
    for pat in INCLUDE:
        for p in sorted(glob.glob(os.path.join(SPEC, pat), recursive=True)):
            rel = os.path.relpath(p, SPEC)
            if not os.path.isfile(p) or rel.startswith("focus-app") or "/focus-app/" in p:
                continue
            if rel.startswith("sql/ddl") or (rel.startswith("docs/sql/") and not rel.endswith("00_SCHEMA_GUIDE.md")):
                continue
            if "__pycache__" in rel or rel.endswith((".pyc", ".png", ".gz", ".xlsx", ".zip")):
                continue
            if p not in seen:
                seen.append(p)
    return seen


def norm(letter, num):
    n = int(num)
    return f"{letter}{n:02d}" if n < 100 else f"{letter}{n}"


def expand_ids(text):
    """Return list of ids in text, ranges expanded."""
    out = []
    spans = []
    for m in RANGE.finditer(text):
        L, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        if b >= a and b - a <= 300:
            out += [norm(L, i) for i in range(a, b + 1)]
            spans.append(m.span())
    for m in TOKEN.finditer(text):
        if any(s <= m.start() < e for s, e in spans):
            continue
        out.append(norm(m.group(1), m.group(2)))
    return out


def stages_in(text):
    """Stage numbers in a text like '06, 10, 14' or '30 (21 after OD-21a)' or '06-17'."""
    base = re.sub(r"\(.*?\)", "", text)
    res = []
    for m in re.finditer(r"\b(\d{2})\s*[" + DASH + r"]\s*(\d{2})\b", base):
        res += [f"{i:02d}" for i in range(int(m.group(1)), int(m.group(2)) + 1)]
    base2 = re.sub(r"\b\d{2}\s*[" + DASH + r"]\s*\d{2}\b", "", base)
    res += re.findall(r"\b(\d{2})\b", base2)
    return sorted(set(res))


def read(rel):
    with open(os.path.join(SPEC, rel), encoding="utf-8", errors="replace") as fh:
        return fh.read().split("\n")


# ---------------------------------------------------------------- catalog
cat_req = {}      # C -> dict(stages, cases, line)
cat_case = {}     # A -> dict(stages, raw, line, text)
cat_lines = read(CATALOG)
for i, ln in enumerate(cat_lines, 1):
    m = re.match(r"\|\s*(C\d{2})\s*\|(.*)\|\s*([^|]*)\|\s*([^|]*)\|\s*$", ln)
    if m:
        cat_req[m.group(1)] = dict(stages=stages_in(m.group(3)), cases=expand_ids(m.group(4)), line=i,
                                   raw=m.group(3).strip(), text=m.group(2).strip())
    m = re.match(r"- \*\*(A\d{2,3}) · ([^*]*?)\*\*", ln)
    if m:
        raw = m.group(2).strip()
        cat_case[norm("A", m.group(1)[1:])] = dict(stages=stages_in(raw), raw=raw, line=i, text=ln)

# ---------------------------------------------------------------- prompts
prompt_files = sorted(glob.glob(os.path.join(SPEC, "prompts/[0-9][0-9]_*.md")))
header = {}   # stage -> dict(needs, reqs, cases, case_flags, lines, text)
sec9 = {}     # stage -> (start,end)
for p in prompt_files:
    rel = os.path.relpath(p, SPEC)
    st = os.path.basename(p)[:2]
    lines = read(rel)
    hl = []
    for i, ln in enumerate(lines, 1):
        if i >= 3 and ln.startswith(">"):
            hl.append((i, ln.lstrip("> ").rstrip()))
        elif i > 3 and hl:
            break
    htext = " ".join(t for _, t in hl).replace("**", "")
    needs = re.search(r"Needs:\s*(.*?)\s*·\s*Produces", htext)
    reqs = re.search(r"Requirement IDs:\s*(.*?)\s*·\s*Acceptance", htext)
    accs = re.search(r"Acceptance\s+cases:\s*(.*)$", htext)
    acc_text = accs.group(1) if accs else ""
    flags = {}
    # flag cases that the header marks as proposed / groundwork / part
    for seg in re.split(r",(?![^(]*\))", acc_text):
        for cid in expand_ids(seg):
            f = []
            for w in ("proposed", "groundwork", "part", "with ", "after"):
                if w in seg:
                    f.append(w.strip())
            flags[cid] = flags.get(cid, []) + f
    header[st] = dict(needs_raw=needs.group(1) if needs else "", needs=stages_in(needs.group(1)) if needs else [],
                      reqs_raw=reqs.group(1) if reqs else "", reqs=expand_ids(reqs.group(1)) if reqs else [],
                      cases_raw=acc_text, cases=expand_ids(acc_text), flags=flags,
                      lines=f"{hl[0][0]}-{hl[-1][0]}" if hl else "", rel=rel)
    s = e = None
    for i, ln in enumerate(lines, 1):
        if re.match(r"##\s+9\b", ln):
            s = i
        elif s and e is None and re.match(r"##\s+(1[0-3])\b", ln):
            e = i - 1
    sec9[st] = (s or 0, e or (len(lines) if s else 0))

# README stage table
readme_needs = {}
for i, ln in enumerate(read(README), 1):
    m = re.match(r"\|\s*(\d{2})\s*\|.*\|\s*([^|]*)\|\s*$", ln)
    if m:
        readme_needs[m.group(1)] = (i, m.group(2).strip(), stages_in(m.group(2)))

# prompt 31 case register
p31_case = {}
in66 = False
for i, ln in enumerate(read(P31), 1):
    if ln.startswith("### 6.6"):
        in66 = True
    elif ln.startswith("### ") and in66:
        in66 = False
    if in66:
        m = re.match(r"\|\s*(A\d{2,3})\s*\|\s*([^|]*)\|\s*([^|]*)\|\s*([^|]*)\|", ln)
        if m:
            p31_case[norm("A", m.group(1)[1:])] = dict(stages=stages_in(m.group(2)), raw=m.group(2).strip(), line=i,
                                                       evidence=m.group(3).strip(), gate=m.group(4).strip())

# ---------------------------------------------------------------- occurrences
occ = []
for p in files():
    rel = os.path.relpath(p, SPEC)
    try:
        lines = read(rel)
    except Exception:
        continue
    st = os.path.basename(rel)[:2] if rel.startswith("prompts/") and re.match(r"\d{2}_", os.path.basename(rel)) else ""
    for i, ln in enumerate(lines, 1):
        ids = expand_ids(ln)
        if not ids:
            continue
        if rel == CATALOG:
            kind = "catalog_register" if ln.startswith("| C") else ("catalog_case" if ln.startswith("- **A") else "catalog_other")
        elif rel == P31 and any(c in p31_case and p31_case[c]["line"] == i for c in ids):
            kind = "p31_table"
        elif st and header.get(st) and header[st]["lines"] and int(header[st]["lines"].split("-")[0]) <= i <= int(header[st]["lines"].split("-")[1]):
            kind = "prompt_header"
        elif st and sec9[st][0] and sec9[st][0] <= i <= sec9[st][1]:
            kind = "prompt_tests"
        elif st:
            kind = "prompt_body"
        elif rel == README:
            kind = "readme"
        else:
            kind = "other"
        stated = ""
        m = re.search(r"\b(?:stage|prompt)s?\s+(\d{2}(?:\s*(?:,|and|–|-)\s*\d{2})*)", ln, re.I)
        if m:
            stated = ",".join(stages_in(m.group(1)))
        for cid in sorted(set(ids)):
            occ.append(dict(id=cid, kind=kind, file=rel, line=i, stage_of_file=st, stated_stage=stated,
                            text=ln.strip().replace("\t", " ")[:300]))

with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as fh:
    fh.write("id\tkind\tfile\tline\tstage_of_file\tstated_stage\ttext\n")
    for o in occ:
        fh.write("\t".join(str(o[k]) for k in ("id", "kind", "file", "line", "stage_of_file", "stated_stage", "text")) + "\n")

by_id = collections.defaultdict(list)
for o in occ:
    by_id[o["id"]].append(o)


def prompt_mentions(cid, st):
    return [o for o in by_id.get(cid, []) if o["stage_of_file"] == st]


# ---------------------------------------------------------------- candidates
cands = []   # (id, weight, type, detail)


def cand(cid, w, typ, detail):
    cands.append((cid, w, typ, detail))


valid_A = set(cat_case)
valid_C = set(cat_req)
for cid, c in cat_case.items():
    for s in c["stages"]:
        if s not in header:
            cand(cid, 5, "CATALOG_STAGE_NO_PROMPT", f"catalog L{c['line']} stage {s}: no prompt")
            continue
        h = header[s]
        mentions = prompt_mentions(cid, s)
        in_tests = [o for o in mentions if o["kind"] == "prompt_tests"]
        if not mentions:
            cand(cid, 4, "CATALOG_STAGE_PROMPT_NEVER_MENTIONS", f"catalog L{c['line']} gives stage {s} ({c['raw']}); {h['rel']} never names {cid}")
        elif cid not in h["cases"] and s not in ("31",):
            cand(cid, 2, "CATALOG_STAGE_NOT_IN_HEADER", f"catalog L{c['line']} stage {s}; {h['rel']} header {h['lines']} lacks it; mentioned at L" + ",".join(str(o['line']) for o in mentions[:6]))
        if mentions and not in_tests and sec9[s][0]:
            cand(cid, 1, "CATALOG_STAGE_NOT_IN_TESTS", f"catalog stage {s}; {h['rel']} §9 L{sec9[s][0]}-{sec9[s][1]} never names {cid}")
    if not any(o["kind"].startswith("prompt") and o["stage_of_file"] not in ("31", "00") for o in by_id.get(cid, [])):
        cand(cid, 4, "CASE_IN_NO_STAGE_PROMPT", f"catalog L{c['line']}: no prompt 01-30 names {cid}")
    # p31 table
    if cid in p31_case:
        if p31_case[cid]["stages"] != c["stages"] or p31_case[cid]["raw"] != c["raw"]:
            w = 4 if p31_case[cid]["stages"] != c["stages"] else 1
            cand(cid, w, "P31_TABLE_STAGE_DIFFERS", f"catalog L{c['line']} '{c['raw']}' vs {P31} L{p31_case[cid]['line']} '{p31_case[cid]['raw']}'")
    else:
        cand(cid, 2, "P31_TABLE_MISSING", f"catalog L{c['line']}; not in {P31} §6.6")

for cid, p in p31_case.items():
    if cid not in cat_case:
        cand(cid, 5, "P31_TABLE_UNKNOWN_CASE", f"{P31} L{p['line']} names {cid}, not in catalog")

for st, h in header.items():
    if st in ("00", "31"):
        continue
    for cid in h["cases"]:
        if cid not in valid_A:
            cand(cid, 5, "HEADER_UNKNOWN_CASE", f"{h['rel']} header {h['lines']} names {cid}; not in catalog")
        elif st not in cat_case[cid]["stages"]:
            cand(cid, 3, "HEADER_CASE_OTHER_STAGE", f"{h['rel']} header {h['lines']} claims {cid} (flags {h['flags'].get(cid)}); catalog L{cat_case[cid]['line']} gives '{cat_case[cid]['raw']}'")
        if "proposed" in (h["flags"].get(cid) or []) and cid in valid_A:
            cand(cid, 1, "HEADER_SAYS_PROPOSED", f"{h['rel']} header {h['lines']} calls {cid} proposed; catalog L{cat_case[cid]['line']} lists it")
    for cid in h["reqs"]:
        if cid not in valid_C:
            cand(cid, 5, "HEADER_UNKNOWN_REQ", f"{h['rel']} header names {cid}")
        elif st not in cat_req[cid]["stages"]:
            cand(cid, 2, "HEADER_REQ_OTHER_STAGE", f"{h['rel']} header {h['lines']} claims {cid}; catalog L{cat_req[cid]['line']} stages '{cat_req[cid]['raw']}'")
    # tests mention a case of another stage
    s, e = sec9[st]
    for cid in sorted({o["id"] for o in occ if o["stage_of_file"] == st and o["kind"] == "prompt_tests" and o["id"].startswith("A")}):
        if cid not in valid_A:
            cand(cid, 5, "TESTS_UNKNOWN_CASE", f"{h['rel']} §9 names {cid}; not in catalog")
        elif st not in cat_case[cid]["stages"]:
            lines_ = [o["line"] for o in by_id[cid] if o["stage_of_file"] == st and o["kind"] == "prompt_tests"]
            cand(cid, 2, "TESTS_CASE_OTHER_STAGE", f"{h['rel']} §9 L{lines_[:5]} names {cid}; catalog '{cat_case[cid]['raw']}'")

for cid, r in cat_req.items():
    for s in r["stages"]:
        if s in header and cid not in header[s]["reqs"]:
            ment = prompt_mentions(cid, s)
            cand(cid, 3 if not ment else 1, "REQ_STAGE_NOT_IN_HEADER", f"catalog L{r['line']} gives {cid} stage {s}; {header[s]['rel']} header lacks it; prompt mentions L" + ",".join(str(o['line']) for o in ment[:5]))
    for a in r["cases"]:
        if a not in valid_A:
            cand(cid, 5, "REQ_CASE_UNKNOWN", f"catalog L{r['line']} lists {a}")
        elif not set(cat_case[a]["stages"]) & set(r["stages"]):
            cand(cid, 2, "REQ_CASE_STAGE_DISJOINT", f"{cid} stages {r['stages']} vs {a} stages {cat_case[a]['stages']}")
    if not any(cid in h["reqs"] for st, h in header.items() if st not in ("00", "31")):
        cand(cid, 3, "REQ_IN_NO_HEADER", f"catalog L{r['line']}")

# every id used anywhere that is not defined
for cid, os_ in by_id.items():
    known = cid in valid_A if cid[0] == "A" else cid in valid_C
    if not known:
        files_ = sorted({f"{o['file']}:{o['line']}" for o in os_})
        cand(cid, 3, "ID_NOT_IN_CATALOG", "; ".join(files_[:8]) + (f" (+{len(files_)-8})" if len(files_) > 8 else ""))
    for o in os_:
        if o["stated_stage"] and cid in valid_A and o["kind"] in ("other", "prompt_body", "prompt_tests", "catalog_other"):
            ss = set(o["stated_stage"].split(","))
            if not ss & set(cat_case[cid]["stages"]):
                cand(cid, 1, "STATED_STAGE_DIFFERS", f"{o['file']}:{o['line']} says stage {o['stated_stage']}; catalog '{cat_case[cid]['raw']}'")

# README needs vs header needs
for st, (ln, raw, sts) in readme_needs.items():
    if st in header and header[st]["needs"] != sts and st not in ("00",):
        cand(f"STAGE{st}", 2, "README_NEEDS_DIFFER", f"{README} L{ln} '{raw}' vs {header[st]['rel']} header '{header[st]['needs_raw']}'")

# needs consistent with case ordering: prompt claims case whose other catalog stage is later than itself and not needed
gmax = collections.defaultdict(int)
for c in cands:
    gmax[c[0]] = max(gmax[c[0]], c[1])
cands.sort(key=lambda c: (-gmax[c[0]], c[0], -c[1]))
with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as fh:
    fh.write("id\tweight\ttype\tdetail\n")
    for c in cands:
        fh.write("\t".join(str(x) for x in c) + "\n")

print(f"files scanned: {len(files())}")
print(f"catalog requirements: {len(cat_req)}  catalog cases: {len(cat_case)}  p31 table rows: {len(p31_case)}  prompt headers: {len(header)}")
print(f"occurrences: {len(occ)}  distinct ids: {len(by_id)}")
print(f"candidates: {len(cands)}  candidate groups (ids): {len({c[0] for c in cands})}")
cnt = collections.Counter(c[2] for c in cands)
print("by type: " + ", ".join(f"{k}={v}" for k, v in cnt.most_common()))
