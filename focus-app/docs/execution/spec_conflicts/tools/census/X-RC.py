#!/usr/bin/env python3
"""X-RC census: reason codes, gap codes, error codes, HTTP statuses and SQL THROW numbers.

Re-runnable with no arguments.  Spec root from $SC_SPEC (default the repository root).
Writes occurrences.tsv and candidates.tsv into $SC_OUT (default: the X-RC unit folder).
Never reads focus-app, sql/ddl or the generated docs/sql/01..14 + INDEX.md.
"""
import os, re, sys, collections

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-RC")))
os.makedirs(OUT, exist_ok=True)

ROOTS = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts", "docs/reference", "docs/sql/00_SCHEMA_GUIDE.md",
         "schema", "sql/programmability", "sql/tests", "sql/seed", "fixtures/policies", "fixtures/economics",
         "tools", ".github"]
EXT = {".md", ".yaml", ".yml", ".json", ".sql", ".py", ".sh", ".csv", ".txt", ".toml", ".cfg", ".ini"}

def files():
    for r in ROOTS:
        p = os.path.join(SPEC, r)
        if os.path.isfile(p):
            yield r
        elif os.path.isdir(p):
            for dp, dn, fn in os.walk(p):
                dn[:] = sorted(d for d in dn if d not in ("focus-app", "ddl", "__pycache__"))
                for f in sorted(fn):
                    if os.path.splitext(f)[1].lower() in EXT:
                        rel = os.path.relpath(os.path.join(dp, f), SPEC)
                        if rel.startswith("focus-app") or rel.startswith("sql/ddl"):
                            continue
                        yield rel

CODE_RE = re.compile(r"(?<![A-Za-z0-9_.$/-])([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?![A-Za-z0-9_(])")
EFFECTS = ["BLOCKS_RUN", "BLOCKS_EXECUTABLE", "BLOCKS_ALL_PLANS", "CONDITIONAL", "INFO"]
EFF_RE = re.compile(r"\b(BLOCKS_RUN|BLOCKS_EXECUTABLE|BLOCKS_ALL_PLANS|BLOCKS_ALL)\b")
NUM_RE = re.compile(r"(?<![\d.,A-Za-z])(5[0-3]\d{3})(?![\d.,]\d)")
RANGE_RE = re.compile(r"`?(5[0-3]\d{3})`?\s*(?:–|-|—|\.\.|to)\s*`?(5[0-3]\d{3})`?")
HTTP2_RE = re.compile(r"`([A-Z][A-Z0-9_]+)`\s*(?:\(|→\s*|=\s*|-> ?)(?:HTTP\s*)?([1-5]\d\d)\b")
HTTP_RE = re.compile(r"\b([1-5]\d\d)\s+`([A-Z][A-Z0-9_*]+)`")
ERRCTX = re.compile(r"THROW|error|raise|refus|reject|guard|trigger|seal|fail|ERROR_NUMBER|errno|number", re.I)
GAPCTX = re.compile(r"\bgaps?\b|ReadinessGap|GapCode|BLOCKS_(RUN|EXECUTABLE|ALL)", re.I)
REASONCTX = re.compile(r"\breasons?\b|ReasonCode|reason code|\bcodes?\b|\bgaps?\b|refus|blocked|withheld|quarantin", re.I)
# identifiers that are not codes
STOP_PREFIX = ("FOCUS_", "SC_", "PK_", "FK_", "IX_", "UX_", "CK_", "DF_", "UQ_", "TR_", "OD_", "XACT_", "SYS_", "ANSI_",
               "QUOTED_", "CONCAT_", "ARITHABORT", "NUMERIC_", "READ_", "ALLOW_", "SNAPSHOT_ISOLATION", "TRY_", "JSON_",
               "ERROR_", "OBJECT_", "SCHEMA_ID", "TYPE_", "COL_", "DB_", "SESSION_", "CURRENT_", "HASHBYTES", "STRING_",
               "IS_SRVROLEMEMBER", "SUSER_", "USER_", "ORIGINAL_", "INDEX_", "DATE_BUCKET", "CHECKSUM_AGG", "APP_NAME",
               "PYTHON", "PIP_", "GITHUB_", "MSSQL_", "SA_", "ACCEPT_EULA", "HTTP_", "PATH_", "LC_", "TZ_", "UTF_", "SHA_",
               "HMAC_", "ISO_", "RFC_", "WCAG_", "ROW_NUMBER", "DENSE_RANK", "PERCENTILE_", "FORMAT_", "DATEADD", "OPENJSON",
               "NEWSEQUENTIALID", "SCOPE_IDENTITY", "PARSE_", "GETUTC", "TRIGGER_NESTLEVEL", "SET_", "FOR_JSON", "IDENT_",
               "APPLOCK_", "SP_", "XP_", "FULLTEXT", "PAD_", "WITHOUT_", "INCLUDE_NULL", "OPTIMIZE_", "MAX_", "MIN_", "LOB_",
               "PAGE_", "ROW_", "DATA_", "STATISTICS_", "AUTO_", "CREATE_", "DROP_", "ALTER_")
STOP = {"NOT_NULL", "IS_NULL", "PRIMARY_KEY", "ON_DELETE", "NO_ACTION", "IS_REWORK", "USED_ON", "REQ_CERT", "CERT_CODE",
        "SOI_", "PLANNED_START", "LOAD_ID"}

def is_code(tok):
    if tok in STOP or tok.startswith(STOP_PREFIX):
        return False
    if re.fullmatch(r"[A-Z]\d+(_\d+)*", tok):
        return False
    return len(tok) >= 5

lines_of = {}
occ = []  # (kind, identity, attrs, file, line, text)

def add(kind, ident, attrs, f, n, text):
    occ.append((kind, ident, attrs, f, n, text.strip().replace("\t", " ")[:400]))

def section(lines, start_pat, stop_pat):
    s = None
    for i, l in enumerate(lines):
        if s is None and re.match(start_pat, l):
            s = i
        elif s is not None and re.match(stop_pat, l):
            return s, i
    return (s, len(lines)) if s is not None else (None, None)

def expand_tokens(cell):
    toks = [t for t in CODE_RE.findall(cell) if is_code(t)]
    toks += [t for t in re.findall(r"`([A-Z][A-Z0-9_]*_\*)`", cell)]
    for a, b in re.findall(r"OD-(\d\d)`?\s*…\s*`?OD-(\d\d)", cell):
        toks += ["OD-%02d" % k for k in range(int(a), int(b) + 1)]
    return toks

# ---------------------------------------------------------------- read everything
for f in files():
    try:
        with open(os.path.join(SPEC, f), encoding="utf-8") as h:
            lines_of[f] = h.read().split("\n")
    except (UnicodeDecodeError, OSError):
        continue

# ---------------------------------------------------------------- catalogs
catalog = collections.defaultdict(dict)  # catname -> code -> attrs
CATS = {
    "09s8": ("docs/reference/09_DATA_SOURCES.md", r"## 8\. ", r"## \d+\. "),
    "07s10": ("docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md", r"## 10\. ", r"## \d+\. "),
    "11s5": ("docs/reference/11_UI_AND_API.md", r"### 5\.2 ", r"#+ "),
}
cat_lines = set()
for cat, (f, a, b) in CATS.items():
    L = lines_of.get(f, [])
    s, e = section(L, a, b)
    if s is None:
        print("WARN: catalog section not found:", cat)
        continue
    status = None
    for i in range(s + 1, e):
        l = L[i]
        cat_lines.add((f, i + 1))
        if cat == "11s5":
            for m in re.finditer(r"\b([1-5]\d\d)\b|`([A-Z][A-Z0-9_*]+)`", l):
                if m.group(1):
                    status = m.group(1)
                elif status:
                    catalog[cat][m.group(2)] = {"http": status, "line": i + 1}
            continue
        if not l.startswith("|") or l.startswith("| ---") or l.startswith("| Code"):
            continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        attrs = {"line": i + 1}
        if cat == "09s8":
            attrs.update(scope=cells[1], effect=cells[2], disp=cells[3])
        else:
            attrs.update(effect=cells[1])
        for t in expand_tokens(cells[0]):
            catalog[cat][t] = attrs
# 06 does not hold one table; collect every code it names (per-group "Reason codes")
for i, l in enumerate(lines_of.get("docs/reference/06_SCHEDULING_CONSTRAINTS.md", [])):
    for t in expand_tokens(l):
        catalog["06"].setdefault(t, {"line": i + 1})

def in_catalog(code):
    hits = []
    for cat, d in catalog.items():
        if code in d:
            hits.append(cat)
        else:
            for k in d:
                if k.endswith("*") and code.startswith(k[:-1]):
                    hits.append(cat)
                    break
    if code.endswith("_NOT_FOUND") and "*_NOT_FOUND" in catalog.get("11s5", {}):
        hits.append("11s5*")
    return hits

# ---------------------------------------------------------------- scan
obj_re = re.compile(r"CREATE\s+(?:OR\s+ALTER\s+)?(PROCEDURE|PROC|TRIGGER|FUNCTION|VIEW)\s+([\w.\[\]]+)", re.I)
for f, L in lines_of.items():
    is_sql = f.endswith(".sql")
    is_py = f.endswith(".py") or f.endswith(".sh")
    is_test = f.startswith("sql/tests/")
    obj = ""
    for n, l in enumerate(L, 1):
        if is_sql:
            m = obj_re.search(l)
            if m:
                obj = m.group(2)
        # THROW numbers
        for m in re.finditer(r"THROW\s+(5\d{4})\s*,\s*N?'([^']*)'", l):
            num, msg = m.group(1), m.group(2)
            mc = re.match(r"([A-Z][A-Z0-9_]+)", msg)
            role = "testfail" if num.startswith("59") else ("raise" if not is_test else "raise_in_test")
            add("THROW", num, "role=%s;obj=%s;msgcode=%s;msg=%s" % (role, obj, mc.group(1) if mc else "", msg[:120]), f, n, l)
        if is_sql and not is_test:
            for m in re.finditer(r"THROW\s+(5\d{4})\s*,\s*(@\w+)", l):
                add("THROW", m.group(1), "role=raise_dynamic;obj=%s" % obj, f, n, l)
        if is_test:
            for m in re.finditer(r"ERROR_NUMBER\(\)\s*(?:<>|=|!=)\s*(5\d{4})", l):
                add("THROW", m.group(1), "role=expect", f, n, l)
            for m in re.finditer(r"ERROR_NUMBER\(\)\s*(?:NOT\s+)?BETWEEN\s+(5\d{4})\s+AND\s+(5\d{4})", l):
                add("THROWRANGE", "%s-%s" % m.groups(), "role=expect", f, n, l)
        if not is_sql:
            for m in RANGE_RE.finditer(l):
                add("THROWRANGE", "%s-%s" % m.groups(), "role=cite", f, n, l)
            for m in NUM_RE.finditer(l):
                num = m.group(1)
                if num.startswith("59") and not ERRCTX.search(l):
                    continue
                if not ERRCTX.search(l) and "`" + num not in l:
                    continue
                codes_here = ",".join(t for t in CODE_RE.findall(l) if is_code(t))
                add("THROW", num, "role=cite;codes=%s" % codes_here, f, n, l)
        # HTTP statuses next to codes (outside 11 s5.2)
        if not is_sql:
            for m in HTTP_RE.finditer(l):
                add("HTTP", m.group(2), "http=%s;catalog=%s" % (m.group(1), "1" if (f, n) in cat_lines else "0"), f, n, l)
            for m in HTTP2_RE.finditer(l):
                add("HTTP", m.group(1), "http=%s;catalog=%s" % (m.group(2), "1" if (f, n) in cat_lines else "0"), f, n, l)
        # codes
        toks = []
        if is_sql or is_py:
            for s in re.findall(r"'([^']*)'|\"([^\"]*)\"", l):
                s = s[0] or s[1]
                toks += [t for t in CODE_RE.findall(s) if is_code(t)]
            if is_sql:  # comments
                c = l.find("--")
                if c >= 0:
                    toks += [t for t in CODE_RE.findall(l[c:]) if is_code(t)]
        else:
            toks = [t for t in CODE_RE.findall(l) if is_code(t)]
        if not toks:
            continue
        effs = sorted(set(e.replace("BLOCKS_ALL", "BLOCKS_ALL_PLANS") if e == "BLOCKS_ALL" else e
                          for e in EFF_RE.findall(l)))
        effs = [e for e in effs if e not in toks or True]
        ctx = ("G" if GAPCTX.search(l) else "") + ("R" if REASONCTX.search(l) else "")
        codes_on_line = [t for t in dict.fromkeys(toks) if t not in EFFECTS and t != "BLOCKS_ALL"]
        for t in codes_on_line:
            attrs = "ctx=%s;effects=%s;ncodes=%d;cat=%s" % (ctx, "/".join(effs), len(codes_on_line), "1" if (f, n) in cat_lines else "0")
            add("CODE", t, attrs, f, n, l)

with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as h:
    h.write("kind\tidentity\tattrs\tfile\tline\ttext\n")
    for o in occ:
        h.write("\t".join(str(x) for x in o) + "\n")

# ---------------------------------------------------------------- candidates
cands = []  # (score, group, identity, detail, places)
by = collections.defaultdict(list)
for o in occ:
    by[(o[0], o[1])].append(o)
def A(o):
    return dict(kv.split("=", 1) for kv in o[2].split(";") if "=" in kv)
def place(o):
    return "%s:%s" % (o[3], o[4])

raised = collections.defaultdict(list)
for (k, i), os_ in by.items():
    if k == "THROW":
        for o in os_:
            if A(o).get("role") in ("raise", "raise_dynamic"):
                raised[i].append(o)

# T1 one number, several message codes
for num, os_ in raised.items():
    codes = collections.defaultdict(list)
    for o in os_:
        a = A(o)
        codes[a.get("msgcode") or a.get("msg", "")[:40] or "(dynamic)"].append(o)
    if len(codes) > 1:
        cands.append((50 + len(codes), "T1_NUMBER_TWO_MEANINGS", num, " | ".join("%s@%s" % (c, place(v[0])) for c, v in codes.items()), []))
# T2/T3 cited or expected but not raised; T4 cited with other code
for (k, num), os_ in by.items():
    if k != "THROW" or num.startswith("59"):
        continue
    for o in os_:
        a = A(o)
        if a.get("role") in ("cite", "expect") and num not in raised:
            cands.append((45 if a["role"] == "expect" else 40, "T2_CITED_NOT_RAISED", num, "role=%s" % a["role"], [place(o)]))
        elif a.get("role") == "cite" and a.get("codes"):
            rc = set(A(r).get("msgcode", "") for r in raised[num])
            here = set(a["codes"].split(","))
            if rc and not (rc & here):
                cands.append((30, "T4_CITED_WITH_OTHER_CODE", num, "doc codes=%s ; SQL msgcodes=%s" % (",".join(sorted(here)), ",".join(sorted(rc))), [place(o)] + [place(r) for r in raised[num][:2]]))
# T5 ranges
for (k, rg), os_ in by.items():
    if k != "THROWRANGE":
        continue
    lo, hi = map(int, rg.split("-"))
    if hi < lo or hi - lo > 200:
        continue
    inside = sorted(n for n in raised if lo <= int(n) <= hi)
    missing = [str(n) for n in range(lo, hi + 1) if str(n) not in raised]
    block = int(str(lo)[:3] + "00")
    near = sorted(n for n in raised if block <= int(n) < block + 100 and not lo <= int(n) <= hi)
    if any(A(o)["role"] == "cite" for o in os_) and (missing or near):
        cands.append((35, "T5_RANGE_VS_RAISED", rg, "not raised in range: %s ; raised in same block outside range: %s" % (",".join(missing) or "-", ",".join(near) or "-"), [place(o) for o in os_]))

# C1 effect disagreements for one code (lines naming <=3 codes or catalog rows)
code_eff = collections.defaultdict(lambda: collections.defaultdict(list))
for cat in ("09s8", "07s10"):
    for c, a in catalog[cat].items():
        for e in EFF_RE.findall(a.get("effect", "")):
            code_eff[c][e.replace("BLOCKS_ALL_PLANS", "BLOCKS_ALL_PLANS")].append("%s#%s" % (cat, a["line"]))
for (k, c), os_ in by.items():
    if k != "CODE":
        continue
    for o in os_:
        a = A(o)
        if a.get("cat") == "1" or not a.get("effects"):
            continue
        if "BLOCKS_ALL_PLANS" in o[5] and "BLOCKS_ALL`" in o[5] or "BLOCKS_ALL " in o[5]:
            continue  # lines that explain the first build's BLOCKS_ALL rename
        if int(a["ncodes"]) <= 2 and "/" not in a["effects"]:
            code_eff[c][a["effects"]].append(place(o))
# markdown table rows: codes in the first cell take the single effect named in the other cells
TEFF = re.compile(r"\b(BLOCKS_RUN|BLOCKS_EXECUTABLE|BLOCKS_ALL_PLANS|CONDITIONAL|INFO)\b")
for f, L in lines_of.items():
    if not f.endswith(".md"):
        continue
    for n, l in enumerate(L, 1):
        if (f, n) in cat_lines or not l.startswith("|") or l.startswith("| ---"):
            continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        effs = set(TEFF.findall(" ".join(cells[1:])))
        if len(effs) != 1:
            continue
        e = effs.pop()
        for t in expand_tokens(cells[0]):
            if t not in EFFECTS and "%s:%d" % (f, n) not in code_eff[t][e]:
                code_eff[t][e].append("%s:%d" % (f, n))
for c, d in code_eff.items():
    if len(d) > 1:
        cands.append((60 + len(d), "C1_CODE_TWO_EFFECTS", c, " | ".join("%s: %s" % (e, ",".join(v[:4])) for e, v in d.items()), []))
# C5 HTTP status disagreements
http = collections.defaultdict(lambda: collections.defaultdict(list))
for c, a in catalog["11s5"].items():
    http[c][a["http"]].append("11s5#%s" % a["line"])
for (k, c), os_ in by.items():
    if k == "HTTP":
        for o in os_:
            a = A(o)
            if a.get("catalog") == "0":
                http[c][a["http"]].append(place(o))
for c, d in http.items():
    if len(d) > 1:
        cands.append((70, "C5_HTTP_TWO_STATUSES", c, " | ".join("%s: %s" % (s, ",".join(v[:4])) for s, v in d.items()), []))
    elif c not in catalog["11s5"] and not in_catalog(c):
        cands.append((25, "C6_HTTP_CODE_NOT_IN_11s5", c, "http=%s" % list(d)[0], list(d.values())[0][:4]))
# C2 gap-context codes absent from every catalog; C3 catalog codes never used elsewhere
all_cat = set()
for d in catalog.values():
    all_cat |= set(d)
for (k, c), os_ in by.items():
    if k != "CODE":
        continue
    gapuses = [o for o in os_ if "G" in A(o)["ctx"] and A(o)["cat"] == "0"]
    hits = in_catalog(c)
    if gapuses and not (set(hits) & {"09s8", "07s10"}):
        files_ = sorted(set(o[3] for o in gapuses))
        cands.append((20 + min(len(files_), 9), "C2_GAP_CODE_NOT_IN_09s8_07s10", c, "in catalogs: %s ; gap-context uses %d in %d files" % (",".join(hits) or "none", len(gapuses), len(files_)), [place(o) for o in gapuses[:5]]))
for cat in ("09s8", "07s10"):
    catfile = CATS[cat][0]
    for c in catalog[cat]:
        if c.endswith("*") or c.startswith("OD-"):
            continue
        uses = [o for o in by.get(("CODE", c), []) if o[3] != catfile]
        if not uses:
            cands.append((15, "C3_LISTED_NEVER_USED", c, "listed in %s line %s, named nowhere else" % (cat, catalog[cat][c]["line"]), []))
# C4 near-aliases of catalog codes in reason context
catset = [c for c in all_cat if not c.endswith("*") and "_" in c]
for (k, c), os_ in by.items():
    if k != "CODE" or c in all_cat or in_catalog(c):
        continue
    ruses = [o for o in os_ if A(o)["ctx"]]
    if not ruses:
        continue
    tc = set(c.split("_"))
    for k2 in catset:
        tk = set(k2.split("_"))
        if len(tk) >= 2 and len(tc) >= 2 and (tk < tc or tc < tk) and len(tc ^ tk) == 1:
            cands.append((18, "C4_NEAR_ALIAS", c, "vs catalog code %s (%s)" % (k2, ",".join(in_catalog(k2))), [place(o) for o in ruses[:4]]))
# C7 stated counts of codes
cnt_re = re.compile(r"\((\d+) (?:codes|causes|reasons)\)|\b(\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) (?:\w+ )?(?:reason|gap|error|cause|refusal|decision) codes\b", re.I)
for f, L in lines_of.items():
    if f.endswith(".sql"):
        continue
    for n, l in enumerate(L, 1):
        for m in cnt_re.finditer(l):
            add("COUNT", m.group(0), "", f, n, l)
            cands.append((10, "C7_STATED_COUNT", m.group(0), "check against the list it counts", ["%s:%d" % (f, n)]))

# C8 codes that a table row states as a readiness gap (scope/effect cell names a gap or an effect) but 09 s8 / 07 s10 lack
GAPCELL = re.compile(r"\bgaps?\b|BLOCKS_(RUN|EXECUTABLE|ALL_PLANS)|\b(DATASET|RUN|POLICY|LINE|JOB|PERSON|TEAM|AIRCRAFT), (INFO|BLOCKS)")
c8 = collections.defaultdict(list)
for f, L in lines_of.items():
    if not f.endswith(".md"):
        continue
    for n, l in enumerate(L, 1):
        if (f, n) in cat_lines or not l.startswith("|") or l.startswith("| ---"):
            continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        if len(cells) < 2 or not GAPCELL.search(" ".join(cells[1:])):
            continue
        for t in expand_tokens(cells[0]):
            if t in EFFECTS:
                continue
            if "09s8" not in in_catalog(t):
                c8[t].append("%s:%d" % (f, n))
for t, v in c8.items():
    cands.append((22, "C8_TABLE_GAP_CODE_NOT_IN_09s8", t, "in catalogs: %s" % (",".join(in_catalog(t)) or "none"), v[:5]))

# C9 disposition stated for a code (Q/B/EO/E) in a table row or a short sentence versus the 09 s8 D column
DISPW = [("Q", re.compile(r"quarantin", re.I)), ("B", re.compile(r"\bBLOCKED\b|\bblocked\b")),
         ("EO", re.compile(r"executable-only|executable only", re.I)), ("E", re.compile(r"\bEXCLUDED\b|\bexcluded\b"))]
def dset(cell):
    return sorted(set(k for k, r in DISPW if r.search(cell)))
for f, L in lines_of.items():
    if not f.endswith(".md"):
        continue
    for n, l in enumerate(L, 1):
        if (f, n) in cat_lines or not l.startswith("|") or l.startswith("| ---"):
            continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        if len(cells) < 2:
            continue
        ds = dset(" ".join(cells[1:]))
        if len(ds) != 1:
            continue
        for t in expand_tokens(cells[0]):
            a = catalog["09s8"].get(t)
            if not a:
                continue
            cd = set(x.strip() for x in re.split(r"[ ,/()+]+", a.get("disp", "")) if x.strip() in ("Q", "B", "EO", "E", "C"))
            if cd and ds[0] not in cd:
                cands.append((55, "C9_DISPOSITION_VS_09s8", t, "09s8 D=%s (line %s) ; here %s" % (a.get("disp"), a["line"], ds[0]), ["%s:%d" % (f, n)]))

cands.sort(key=lambda x: (-x[0], x[1], x[2]))
with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as h:
    h.write("score\tgroup\tidentity\tdetail\tplaces\n")
    for c in cands:
        h.write("%d\t%s\t%s\t%s\t%s\n" % (c[0], c[1], c[2], c[3], " ".join(c[4])))

kinds = collections.Counter(o[0] for o in occ)
groups = collections.Counter(c[1] for c in cands)
print("files scanned: %d" % len(lines_of))
print("occurrences: %d (%s)" % (len(occ), ", ".join("%s %d" % kv for kv in sorted(kinds.items()))))
print("distinct things: %d" % len(by))
print("catalog sizes: %s" % ", ".join("%s %d" % (k, len(v)) for k, v in sorted(catalog.items())))
print("candidates: %d (%s)" % (len(cands), ", ".join("%s %d" % kv for kv in sorted(groups.items()))))
