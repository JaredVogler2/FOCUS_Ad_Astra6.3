#!/usr/bin/env python3
"""X-DEC census: decision / open-question / conflict ids wherever cited.

Re-runnable with no arguments.  Spec root from $SC_SPEC (default the repository root).
Writes occurrences.tsv and candidates.tsv into $SC_OUT (default the X-DEC unit folder) and prints counts only.
Families: D, OD, DEC, R, L, X, Q, LG (register: docs/reference/04_DECISIONS_AND_LESSONS.md),
C-nn and P-nn (docs/reference/12_GRIDIRON.md sections 17/18), SP-* (docs/reference/15_SCORING_POLICY_DECISION.md).
"""
import json, os, re, sys, glob, collections

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-DEC")))
os.makedirs(OUT, exist_ok=True)

REG = "docs/reference/04_DECISIONS_AND_LESSONS.md"
GRID = "docs/reference/12_GRIDIRON.md"
SPP = "docs/reference/15_SCORING_POLICY_DECISION.md"


def files():
    pats = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts/*.md", "docs/reference/*.md",
            "docs/sql/00_SCHEMA_GUIDE.md", "schema/*.yaml", "schema/*.json", "schema/tables/*.yaml",
            "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/**/*", "fixtures/policies/*.json",
            "fixtures/economics/**/*", "tools/**/*", ".github/**/*"]
    seen = []
    for p in pats:
        for f in sorted(glob.glob(os.path.join(SPEC, p), recursive=True)):
            rel = os.path.relpath(f, SPEC)
            if os.path.isfile(f) and "focus-app" not in rel and rel not in seen:
                seen.append(rel)
    return seen


def lines_of(rel):
    try:
        with open(os.path.join(SPEC, rel), encoding="utf-8") as fh:
            return fh.read().split("\n")
    except (UnicodeDecodeError, OSError):
        return []


ID_RE = re.compile(r"(?<![-A-Za-z0-9_])(?:(OD|DEC|LG|D|R|L|X|C|P)-(\d{2})([a-c])?|SP-(0|A\d|B\d|P\d{1,2})|Q(\d{1,2}))(?![0-9A-Za-z_])")
DATE_RE = re.compile(r"20\d\d-\d\d-\d\d")
DECIDED_RE = re.compile(r"\b(decided|confirmed|settled|ruled|owner_decision|adopted)\b", re.I)
OPEN_RE = re.compile(r"\b(open|undecided|pending|open_decision|proposed|owner only|not adopted|until (?:the owner|decided|confirmed))\b", re.I)
STOP = set("the a an and or of to in on for with by from is are be as at it its this that per not no any every one each "
           "than then when what which who how only into stays stay team teams score plan plans live rule rules".split())


def ident(m):
    if m.group(1):
        return f"{m.group(1)}-{m.group(2)}", m.group(1), (m.group(3) or "")
    if m.group(4):
        g = m.group(4)
        fam = "SP-P" if g.startswith("P") else "SP"
        return f"SP-{g}", fam, ""
    return f"Q{int(m.group(5))}", "Q", ""


def words(t):
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z_]{3,}", t)} - STOP


# ---------------------------------------------------------------- register
def parse_register():
    reg = {}
    L = lines_of(REG)
    sec = None
    for i, t in enumerate(L, 1):
        h = re.match(r"^## (\d)\.", t)
        if h:
            sec = h.group(1)
        m = re.match(r"^- \*\*(D-\d\d) (.*?)\*\*", t)
        if m and sec == "2":
            title = m.group(2)
            d = DATE_RE.search(title)
            auth = re.search(r"\b(owner|engineering|data|rebuild)\b", title)
            body = " ".join(L[i - 1:i + 8])
            st = "DECIDED"
            if "Superseded" in body.split("- **D-")[1] if "- **D-" in body else False:
                st = "DECIDED_PARTLY_SUPERSEDED"
            if m.group(1) == "D-33":
                st = "REBUILD_DEFAULT"
            reg[m.group(1)] = dict(file=REG, line=i, status=st, date=d.group(0) if d else "",
                                   auth=auth.group(1) if auth else "", title=title, words=words(title))
            continue
        cells = [c.strip() for c in t.strip().strip("|").split("|")] if t.startswith("|") else []
        if not cells:
            m = re.match(r"^\d+\. \*\*(L-\d\d) (.*?)\*\*", t)
            if m:
                reg[m.group(1)] = dict(file=REG, line=i, status="LESSON", date="", auth="", title=m.group(2),
                                       words=words(m.group(2)))
            continue
        c0 = cells[0]
        if sec == "3" and re.fullmatch(r"OD-\d\d", c0):
            s = cells[2]
            st = ("PARTLY_DECIDED" if s.lower().startswith("partly") else "DECIDED" if "Decided" in s else "OPEN")
            d = DATE_RE.search(s)
            reg[c0] = dict(file=REG, line=i, status=st, date=d.group(0) if d else "", auth="owner",
                           title=cells[1], words=words(cells[1]), effect=cells[3])
        elif sec == "4" and re.fullmatch(r"DEC-\d\d", c0):
            a, s = cells[2], cells[3]
            if re.search(r"Decided|Settled", a + " " + s):
                st = "DECIDED"
            elif a.startswith("E"):
                st = "ENGINEERING"
            else:
                st = "OPEN"
            d = DATE_RE.search(a + s)
            reg[c0] = dict(file=REG, line=i, status=st, date=d.group(0) if d else "", auth=a, title=cells[1],
                           words=words(cells[1]), default=s)
        elif sec == "5" and re.fullmatch(r"R-\d\d", c0):
            reg[c0] = dict(file=REG, line=i, status="DECIDED", date="", auth="rebuild", title=cells[1][:160],
                           words=words(cells[1][:200]))
        elif sec == "7" and re.fullmatch(r"LG-\d\d", c0):
            reg[c0] = dict(file=REG, line=i, status="GATE", date="", auth="", title=cells[1], words=words(cells[1]))
        elif sec == "8" and re.fullmatch(r"Q\d+", c0):
            reg[c0] = dict(file=REG, line=i, status="OPEN", date="", auth="owner", title=cells[1],
                           words=words(cells[1]), default=cells[2])
        elif sec == "9" and re.fullmatch(r"X-\d\d", c0):
            reg[c0] = dict(file=REG, line=i, status="RESOLVED", date="", auth="", title=cells[1],
                           words=words(cells[1]), default=cells[4])
    L = lines_of(GRID)
    sec = None
    for i, t in enumerate(L, 1):
        h = re.match(r"^## (\d+)\.", t)
        if h:
            sec = h.group(1)
        if not t.startswith("|"):
            continue
        cells = [c.strip() for c in t.strip().strip("|").split("|")]
        if sec == "17" and re.fullmatch(r"C-\d\d", cells[0]):
            reg[cells[0]] = dict(file=GRID, line=i, status="RESOLVED", date="", auth="", title=cells[1],
                                 words=words(cells[1]), default=cells[2])
        if sec == "18" and re.fullmatch(r"P-\d\d", cells[0]):
            reg[cells[0]] = dict(file=GRID, line=i, status="DEPENDENCY", date="", auth="", title=cells[2],
                                 words=words(cells[2]))
        if sec == "18" and re.fullmatch(r"OD-\d\d", cells[0]):
            reg.setdefault("_grid_od", {})[cells[0]] = (i, cells[2])
    L = lines_of(SPP)
    for i, t in enumerate(L, 1):
        if not t.startswith("|"):
            continue
        cells = [c.strip() for c in t.strip().strip("|").split("|")]
        if re.fullmatch(r"SP-(0|A\d|B\d)", cells[0]) and len(cells) >= 4:
            s = cells[2]
            st = ("CONFIRMED" if "Confirmed" in s else "ADOPTED" if "Adopted" in s else
                  "PROPOSED" if "Proposed" in s else "OPEN")
            reg[cells[0]] = dict(file=SPP, line=i, status=st, date="", auth=cells[3], title=cells[1],
                                 words=words(cells[1]))
        m = re.match(r"(SP-P\d+) (.*)", cells[0])
        if m:
            reg[m.group(1)] = dict(file=SPP, line=i, status="PROPERTY", date="", auth="", title=m.group(2),
                                   words=words(m.group(2) + " " + cells[1]))
    return reg


# ---------------------------------------------------------------- occurrences
def json_attrs(rel, L):
    """line -> (policy key, authority) for "ref" lines of bundle values."""
    out = {}
    try:
        d = json.load(open(os.path.join(SPEC, rel), encoding="utf-8"))
    except Exception:
        return out
    vals = d.get("values", {}) if isinstance(d, dict) else {}
    if not isinstance(vals, dict):
        return out
    for k, v in vals.items():
        if not isinstance(v, dict) or "ref" not in v:
            continue
        kl = next((i for i, t in enumerate(L) if t.strip().startswith(json.dumps(k) + ":")), None)
        if kl is None:
            continue
        for j in range(kl, min(len(L), kl + 400)):
            if L[j].strip().startswith('"ref"'):
                out[j + 1] = (k, v.get("authority", ""))
                break
    for lst, st in (("open_decisions", "BUNDLE_OPEN"), ("decided_decisions", "BUNDLE_DECIDED")):
        for o in d.get(lst, []) if isinstance(d, dict) else []:
            pat = '"id": ' + json.dumps(o.get("id"))
            # find within the list section
            start = next((i for i, t in enumerate(L) if t.strip().startswith(json.dumps(lst))), 0)
            for j in range(start, len(L)):
                if pat in L[j]:
                    out[j + 1] = (lst, st + ("|" + o.get("decided_on", "") if o.get("decided_on") else ""))
                    break
    return out


def main():
    reg = parse_register()
    grid_od = reg.pop("_grid_od", {})
    occ = []
    for rel in files():
        L = lines_of(rel)
        ja = json_attrs(rel, L) if rel.endswith(".json") else {}
        sec = ""
        for i, t in enumerate(L, 1):
            if t.startswith("#"):
                sec = t.strip("# ").strip()[:60]
            ms = list(ID_RE.finditer(t))
            for k, m in enumerate(ms):
                iid, fam, sub = ident(m)
                if fam in ("C", "P") and rel != GRID and not re.search(r"gridiron|12_GRIDIRON|Gridiron", t + rel, re.I):
                    # bare C-nn / P-nn outside Gridiron context are other families
                    fam_ctx = "OTHER"
                else:
                    fam_ctx = fam
                lo = ms[k - 1].end() if k else max(0, m.start() - 50)
                hi = ms[k + 1].start() if k + 1 < len(ms) else min(len(t), m.end() + 90)
                win = t[max(lo, m.start() - 50):hi]
                claim = ""
                if DECIDED_RE.search(win):
                    claim = "DECIDED"
                if OPEN_RE.search(win):
                    claim = (claim + "+OPEN") if claim else "OPEN"
                d = DATE_RE.search(t[m.end():m.end() + 40]) or DATE_RE.search(t[max(0, m.start() - 30):m.start()])
                auth = ""
                if i in ja:
                    auth = ja[i][1] + ":" + ja[i][0]
                is_def = reg.get(iid, {}).get("file") == rel and reg.get(iid, {}).get("line") == i
                occ.append(dict(id=iid + sub, base=iid, fam=fam_ctx, file=rel, line=i, section=sec, claim=claim,
                                date=d.group(0) if d else "", auth=auth, define="Y" if is_def else "",
                                gloss=" ".join(sorted(words(win) - {iid.lower()}))[:200], text=t.strip()[:300]))
    with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as fh:
        cols = ["id", "fam", "file", "line", "section", "define", "claim", "date", "auth", "gloss", "text"]
        fh.write("\t".join(cols) + "\n")
        for o in occ:
            fh.write("\t".join(str(o[c]).replace("\t", " ") for c in cols) + "\n")

    # ---------------------------------------------------------------- candidates
    cand = collections.defaultdict(list)  # id -> [(score, kind, detail, file, line)]

    def add(iid, score, kind, detail, o=None, f="", ln=0):
        cand[iid].append((score, kind, detail, o["file"] if o else f, o["line"] if o else ln))

    fams_with_reg = {"D", "OD", "DEC", "R", "L", "X", "Q", "LG", "C", "P", "SP", "SP-P"}
    used = collections.Counter()
    for o in occ:
        if o["fam"] == "OTHER":
            continue
        r = reg.get(o["base"])
        if not o["define"]:
            used[o["base"]] += 1
        if r is None:
            if o["fam"] in fams_with_reg:
                add(o["base"], 9, "UNKNOWN_ID", "cited but not defined in its register", o)
            continue
        st = r["status"]
        # authority labels in bundles
        if o["auth"]:
            a = o["auth"].split(":")[0]
            if a == "open_decision" and st in ("DECIDED", "ENGINEERING"):
                add(o["base"], 8, "LABEL_VS_REGISTER", f"bundle label open_decision but register {st}", o)
            if a == "owner_decision" and st in ("OPEN", "PROPOSED"):
                add(o["base"], 8, "LABEL_VS_REGISTER", f"bundle label owner_decision but register {st}", o)
            if a == "BUNDLE_OPEN" and st in ("DECIDED",):
                add(o["base"], 8, "LIST_VS_REGISTER", "bundle open_decisions lists a decided id", o)
            if a.startswith("BUNDLE_DECIDED"):
                if st in ("OPEN", "PROPOSED", "PARTLY_DECIDED"):
                    add(o["base"], 8, "LIST_VS_REGISTER", f"bundle decided_decisions lists a register-{st} id", o)
                dd = a.split("|")[1] if "|" in a else ""
                if dd and r["date"] and dd != r["date"]:
                    add(o["base"], 8, "DATE", f"decided_on {dd} vs register {r['date']}", o)
        # status claims in prose
        if not o["define"] and o["fam"] in ("OD", "DEC", "Q", "SP"):
            c = o["claim"]
            if c == "DECIDED" and st in ("OPEN", "PROPOSED"):
                add(o["base"], 6, "CLAIM_DECIDED_VS_OPEN", f"text near id says decided; register {st}", o)
            if c == "OPEN" and st in ("DECIDED", "CONFIRMED", "ADOPTED"):
                add(o["base"], 5, "CLAIM_OPEN_VS_DECIDED", f"text near id says open; register {st}", o)
        if o["date"] and r["date"] and o["date"] != r["date"] and o["fam"] in ("D", "OD", "DEC"):
            add(o["base"], 7, "DATE", f"date {o['date']} vs register {r['date']}", o)
        # gloss vs title of the cited id (possible mis-citation)
        if not o["define"] and o["fam"] in ("D", "OD", "DEC", "Q", "R", "X", "C", "SP", "SP-P", "LG"):
            g = set(o["gloss"].split())
            own = len(g & r["words"])
            best, bid = own, o["base"]
            for k2, r2 in reg.items():
                if k2 != o["base"] and k2.split("-")[0] == o["base"].split("-")[0] and k2[0] == o["base"][0]:
                    s2 = len(g & r2["words"])
                    if s2 > best:
                        best, bid = s2, k2
            if best >= own + 3 and own == 0:
                add(o["base"], 2, "GLOSS_FITS_OTHER_ID", f"words near id fit {bid} ({best}) better than own ({own})", o)
    # registered but never cited outside the register line
    for k, r in reg.items():
        if used[k] == 0:
            add(k, 1, "NEVER_CITED", "defined but never cited elsewhere", f=r["file"], ln=r["line"])
    # ranges and next-free statements
    fam_max = collections.defaultdict(lambda: (999, -1))
    for k in reg:
        m = re.match(r"(SP-[ABP]|[A-Z]+)-?(\d+)$", k.replace("SP-0", "SP-X0"))
        if m:
            lo, hi = fam_max[m.group(1)]
            fam_max[m.group(1)] = (min(lo, int(m.group(2))), max(hi, int(m.group(2))))
    rng = re.compile(r"(?<![-A-Za-z])(SP-[ABP]|OD|DEC|LG|D|R|L|X|C|P|Q)-?(\d{1,2})\s*(?:…|\.\.\.?|–|—|to|through)\s*(?:\1-?)?(\d{1,2})(?!\d)")
    nf = re.compile(r"[Nn]ext free (?:number|id)[^.]*?\*?\*?((?:D|OD|DEC|R|L|X|C)-\d\d)")
    for rel in files():
        for i, t in enumerate(lines_of(rel), 1):
            for m in rng.finditer(t):
                f, a, b = m.group(1), int(m.group(2)), int(m.group(3))
                if f in ("C", "P") and rel != GRID and "Gridiron" not in t and "12_GRIDIRON" not in t:
                    continue
                if f not in ("Q",) and not m.group(0)[len(f):].startswith("-"):
                    continue  # bare C01, R1, L1 ... belong to other id families (requirements, reports, quarters)
                lo, hi = fam_max.get(f, (None, None))
                if hi is None or hi < 0:
                    continue
                if b > hi or a < lo:
                    add(f"{f}-range", 7, "RANGE_BEYOND_REGISTER", f"{m.group(0)} vs register {lo}..{hi}", f=rel, ln=i)
                elif a == lo and b != hi:
                    add(f"{f}-range", 3, "RANGE_SHORT_OF_REGISTER", f"{m.group(0)} vs register {lo}..{hi}", f=rel, ln=i)
            for m in nf.finditer(t):
                f, n = m.group(1).split("-")
                hi = fam_max[f][1]
                if int(n) != hi + 1:
                    add("next-free", 8, "NEXT_FREE", f"{m.group(0)} but register max {f}-{hi:02d}", f=rel, ln=i)
    # Gridiron page OD rows vs register
    for k, (ln, s) in grid_od.items():
        r = reg.get(k)
        if r and ("Open" in s) != (r["status"] in ("OPEN",)):
            add(k, 6, "PAGE12_OD_STATUS", f"page 12 says '{s[:60]}' vs register {r['status']}", f=GRID, ln=ln)
    groups = sorted(cand.items(), key=lambda kv: (-max(x[0] for x in kv[1]), -len({x[1] for x in kv[1]}), kv[0]))
    with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as fh:
        fh.write("group\tscore\tkind\tdetail\tfile\tline\tregister\n")
        for k, lst in groups:
            r = reg.get(k)
            rr = f"{r['file']}:{r['line']} {r['status']} {r['date']}" if r else ""
            for s, kind, det, f, ln in sorted(lst, key=lambda x: -x[0]):
                fh.write(f"{k}\t{s}\t{kind}\t{det}\t{f}\t{ln}\t{rr}\n")
    distinct = len({o["base"] for o in occ if o["fam"] != "OTHER"})
    serious = sum(1 for k, l in groups if max(x[0] for x in l) >= 3)
    print(f"files={len(files())} register_ids={len(reg)} occurrences={len(occ)} distinct_ids={distinct} "
          f"candidate_groups={len(groups)} groups_score>=3={serious} candidate_rows={sum(len(l) for _, l in groups)}")


if __name__ == "__main__":
    main()
