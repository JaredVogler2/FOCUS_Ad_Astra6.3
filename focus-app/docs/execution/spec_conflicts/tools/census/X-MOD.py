#!/usr/bin/env python3
"""Census X-MOD: application modules and files across stages.

Re-runnable with no arguments from any directory.  Specification root from $SC_SPEC
(default the repository root); output directory from $SC_OUT
(default the X-MOD unit directory).  Writes occurrences.tsv and candidates.tsv; prints counts only.

Occurrence = one mention of an application file/module path (focus/..., tools/..., tests/..., app.py,
pyproject.toml, docs/execution/..., evidence/..., config/..., fixtures/..., templates/static, dotted
focus.* module names) with: file, line, section, role (produces / needs / deliverable / arch_map / ref),
the stage of the prompt it stands in, the stages the line attributes to it, and the line text.

Candidate kinds (grouped by identity, most divergent first):
  MULTI_CREATOR   one identity listed as produced/deliverable by more than one stage prompt
  ARCH_STAGE      the module map of docs/reference/02_ARCHITECTURE.md names stages that differ from the creators
  ATTRIB_STAGE    a line elsewhere attributes the identity to a stage that does not create it
  NOT_CREATED     referenced (used/imported/relied on) but no stage prompt creates it and the spec repo lacks it
  NOT_IN_ARCH     a focus/ module created by a prompt but absent from the architecture module map
  ARCH_NOT_CREATED  in the architecture module map but no prompt creates it
  NEAR_DUP        two different identities with the same leaf name (possible two paths for one thing)
"""
import os, re, glob, collections

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-MOD")))
os.makedirs(OUT, exist_ok=True)

INCLUDE = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts/README.md", "prompts/*.md", "docs/reference/*.md",
           "docs/sql/00_SCHEMA_GUIDE.md", "schema/*.yaml", "schema/*.json", "schema/tables/*.yaml",
           "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/*", "fixtures/policies/*.json",
           "fixtures/economics/*", "tools/*", ".github/workflows/*"]

ROOTS = r"(?:queries|focus|tools|tests|evidence|config|fixtures|templates|static|native|scripts|deploy|ops|bench|benchmarks|docs/execution|docs/runbooks|docs/release|docs/review|docs/operations|docs/decisions|review|release|artifacts|reports)"
PATH_RE = re.compile(r"(?<![\w/.\-])(" + ROOTS + r"/[\w./{},*<>\-]*[\w}*>/]|app\.py|pyproject\.toml|uv\.lock|requirements[\w.\-]*\.txt|manifest\.json|manifest\.yml|Procfile|\.gitlab-ci\.yml|Dockerfile|Makefile|runtime\.txt|wsgi\.py|conftest\.py)")
DOTTED_RE = re.compile(r"(?<![\w./\-])(focus(?:\.(?!usp_|fn_|tr_|ix_)[a-z_][a-z0-9_]*)+)(?![A-Za-z0-9_])")
STAGE_RE = re.compile(r"\b(?:[Ss]tages?|[Pp]rompts?)\s+(\d\d)(?:\s*[–-]\s*(\d\d))?((?:\s*(?:,|and|or)\s*\d\d)*)")
BARE_RE = re.compile(r"`([a-z_][a-z0-9_]*\.py)`")


def files():
    seen = []
    for pat in INCLUDE:
        for p in sorted(glob.glob(os.path.join(SPEC, pat))):
            rel = os.path.relpath(p, SPEC)
            if os.path.isfile(p) and not rel.startswith("focus-app") and rel not in seen:
                seen.append(rel)
    return seen


def expand(tok):
    m = re.search(r"\{([^{}]*)\}", tok)
    if not m:
        return [tok]
    out = []
    for alt in m.group(1).split(","):
        out.extend(expand(tok[:m.start()] + alt.strip() + tok[m.end():]))
    return out


def norm(p):
    p = p.rstrip(".,;:)").rstrip("/")
    if p.endswith(".py"):
        p = p[:-3]
    if p.endswith("/__init__"):
        p = p[:-9]
    return p


def stages_in(text):
    out = set()
    for m in STAGE_RE.finditer(text):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if 0 <= a <= 31 and a <= b <= 31:
            out.update(range(a, b + 1))
        for x in re.findall(r"\d\d", m.group(3) or ""):
            out.add(int(x))
    return out


def scan():
    occ = []
    for rel in files():
        path = os.path.join(SPEC, rel)
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except UnicodeDecodeError:
            continue
        pm = re.match(r"prompts/(\d\d)_", rel)
        stage = int(pm.group(1)) if pm else None
        section = ""
        in_header = stage is not None
        produces_seen = False
        in_deliv = False
        arch_map = False
        for i, line in enumerate(lines, 1):
            if line.startswith("#") and not line.startswith("#!") and re.match(r"#+ ", line):
                if line.startswith("## ") or line.startswith("# "):
                    in_deliv = stage is not None and "Deliverables" in line
                    arch_map = rel == "docs/reference/02_ARCHITECTURE.md" and line.startswith("## 3.")
                section = line.strip("# ").strip()[:60]
                if line.startswith("## "):
                    in_header = False
            if in_header and not line.startswith(">") and i > 2 and line.strip():
                in_header = False
            attrib = stages_in(line)
            toks = []  # (pos, raw, ident, form)
            scan_line = line
            if re.search(r"/\{[^}`]*$", line) and i < len(lines):
                scan_line = line + lines[i].lstrip("> ").strip()
            for m in PATH_RE.finditer(scan_line):
                if m.start() >= len(line):
                    continue
                raw = m.group(1)
                if "<" in raw and ">" not in raw:
                    continue
                for e in expand(raw):
                    toks.append((m.start(), raw, norm(e), "path"))
            for m in DOTTED_RE.finditer(line):
                raw = m.group(1)
                toks.append((m.start(), raw, raw.replace(".", "/"), "dotted"))
            # bare module names following a path on the same line (module-map style)
            dirs = [(p, ident) for p, raw, ident, f in toks if f == "path" and ident.startswith("focus/")]
            for m in (BARE_RE.finditer(line) if not (arch_map and line.startswith("|")) else []):
                prev = [d for d in dirs if d[0] < m.start()]
                if prev and not PATH_RE.match(line, m.start() + 1):
                    base = prev[-1][1]
                    base = base if line[prev[-1][0]:].split("`")[0].endswith("/") else os.path.dirname(base)
                    toks.append((m.start(), m.group(1), norm(base + "/" + m.group(1)), "bare"))
            if arch_map and line.startswith("| `"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                attrib = stages_in("stage " + cells[-1].replace(", ", ",").replace(",", " and ").replace("–", "-")) if cells else set()
                if re.search(r"\d\d\+", cells[-1]):
                    attrib = set(range(int(re.search(r"(\d\d)\+", cells[-1]).group(1)), 32))
                if re.match(r"^\d\d[–-]\d\d", cells[-1].split(",")[-1].strip()):
                    pass
                cell0 = cells[0]
                cur = None
                for m in re.finditer(r"`([^`]+)`|\(([^)]*)\)", cell0):
                    if m.group(1):
                        t = m.group(1)
                        if "/" in t:
                            cur = t
                            if not t.endswith("/") and not t.endswith(".py"):
                                cur = t
                        elif t.endswith(".py") and cur:
                            d = cur if cur.endswith("/") else os.path.dirname(cur) + "/"
                            toks.append((m.start(), t, norm(d + t), "bare"))
                    elif m.group(2) and cur and cur.endswith("/"):
                        for n in re.findall(r"`([a-z_]+)`", m.group(2)):
                            toks.append((m.start(), n, norm(cur + n), "bare"))
            seen_here = set()
            for pos, raw, ident, form in toks:
                key = (ident, form)
                if key in seen_here:
                    continue
                seen_here.add(key)
                if in_header:
                    pi = line.find("Produces")
                    role = "produces" if (produces_seen or (pi >= 0 and pi < pos)) else "needs"
                elif arch_map and line.startswith("|"):
                    role = "arch_map"
                elif in_deliv:
                    role = "deliverable"
                elif stage is not None and ident.startswith(("tests/", "evidence/")):
                    role = "tests"
                else:
                    role = "ref"
                occ.append(dict(ident=ident, raw=raw, form=form, file=rel, line=i, section=section, role=role,
                                stage="" if stage is None else "%02d" % stage,
                                attrib=",".join("%02d" % s for s in sorted(attrib)), text=line.strip()))
            if in_header and "Produces" in line:
                produces_seen = True
    return occ


FUNC_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)\(|\bdef ([a-z_][a-z0-9_]*)\(|\bclass ([A-Z][A-Za-z0-9_]*)\b")
MOD_RE = re.compile(r"`(focus/[\w/]+\.py)`|^#+ .*`(focus/[\w/]+\.py)`|^# (focus/[\w/]+\.py)")


def scan_functions():
    """function/class name -> module, from module tables, module headings and module code blocks."""
    out = []
    for rel in files():
        if not rel.startswith(("prompts/", "docs/reference/")):
            continue
        lines = open(os.path.join(SPEC, rel), encoding="utf-8").read().splitlines()
        ctx = None
        for i, line in enumerate(lines, 1):
            if line.startswith("## "):
                ctx = None
            m = re.match(r"^#+ .*?`(focus/[\w/]+\.py)`", line) or re.match(r"^# (focus/[\w/]+\.py)", line)
            if m:
                ctx = m.group(1)
                continue
            if line.startswith("#"):
                ctx = None
            mod = None
            if line.startswith("|"):
                cells = line.strip().strip("|").split("|")
                mods = re.findall(r"`(focus/[\w/]+\.py)`", cells[0]) if cells else []
                if len(mods) == 1:
                    mod = mods[0]
                    body = "|".join(cells[1:])
                else:
                    continue
            elif ctx:
                mod, body = ctx, line
            else:
                continue
            for fm in FUNC_RE.finditer(body):
                name = fm.group(1) or fm.group(2) or fm.group(3)
                if name in ("dataclass", "frozen", "dict", "list", "tuple", "set", "int", "str", "round", "len", "min", "max", "sum", "Mapping", "Literal", "Callable", "Protocol", "Optional", "frozenset", "Exception", "ValueError", "isinstance", "sorted", "range", "floor", "ceil", "abs", "any", "all", "COUNT", "SUM", "Decimal", "datetime", "field", "Path", "bool", "float", "hash", "sha256", "exp", "super", "type", "Enum", "IntEnum", "NamedTuple", "TypedDict", "Iterable", "Sequence", "Iterator"):
                    continue
                out.append((name, norm(mod), rel, i, line.strip()))
    return out


def resolve_dotted(occ):
    paths = {o["ident"] for o in occ if o["form"] != "dotted"}
    for o in occ:
        if o["form"] != "dotted":
            continue
        parts = o["ident"].split("/")
        for k in range(len(parts), 1, -1):
            cand = "/".join(parts[:k])
            if cand in paths:
                o["ident"] = cand
                break
        else:
            # drop a trailing function/class-like component when deeper than package.module
            if len(parts) > 2:
                o["ident"] = "/".join(parts[:-1])


def main():
    occ = scan()
    resolve_dotted(occ)
    cols = ["ident", "role", "stage", "attrib", "form", "file", "line", "section", "raw", "text"]
    with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as f:
        f.write("\t".join(cols) + "\n")
        for o in occ:
            f.write("\t".join(str(o[c]).replace("\t", " ") for c in cols) + "\n")

    by = collections.defaultdict(list)
    for o in occ:
        by[o["ident"]].append(o)
    creators = {k: sorted({o["stage"] for o in v if o["role"] in ("produces", "deliverable")}) for k, v in by.items()}
    arch = {k: sorted({s for o in v if o["role"] == "arch_map" for s in o["attrib"].split(",") if s}) for k, v in by.items()}
    created_any = {k for k, v in creators.items() if v}

    def created_or_parent(ident):
        p = ident
        while p:
            if p in created_any:
                return p
            if "/" not in p:
                return None
            p = os.path.dirname(p)
        return None

    def exists_in_spec(ident):
        for ext in ("", ".py", ".md", ".json", ".yaml", ".sql", ".sh", ".txt", ".yml"):
            if os.path.exists(os.path.join(SPEC, ident + ext)):
                return True
        return any(glob.glob(os.path.join(SPEC, ident + "*")))

    cands = []  # (identity, kind, score, detail, refs)

    def refs(v, roles=None, limit=8):
        r = [o for o in v if roles is None or o["role"] in roles]
        return "; ".join("%s:%d[%s%s]" % (o["file"], o["line"], o["role"], ("@" + o["attrib"]) if o["attrib"] else "") for o in r[:limit]) + (" ..+%d" % (len(r) - limit) if len(r) > limit else "")

    for k, v in by.items():
        if any(x in k for x in ("<", "*", "NN")):
            continue
        cr = creators[k]
        if len(cr) > 1 and not k.startswith(("tests/", "evidence/")):
            cands.append((k, "MULTI_CREATOR", 10 + len(cr), "created by stages " + ",".join(cr), refs(v, ("produces", "deliverable"))))
        if arch[k]:
            a = set(arch[k])
            if cr and not set(cr) <= a:
                cands.append((k, "ARCH_STAGE", 9 if not (set(cr) & a) else 6, "arch map stages %s vs creators %s" % (",".join(sorted(a)), ",".join(cr)), refs(v, ("arch_map", "produces", "deliverable"))))
            if not cr:
                par = created_or_parent(k)
                cands.append((k, "ARCH_NOT_CREATED", 7 if not par else 3, "in arch map (stages %s); creators none%s" % (",".join(sorted(a)), "; parent %s created by %s" % (par, ",".join(creators[par])) if par else ""), refs(v, ("arch_map",))))
        if cr:
            for o in v:
                if o["role"] in ("ref", "needs") and o["attrib"] and o["file"].startswith(("prompts/", "docs/reference/")):
                    at = set(o["attrib"].split(","))
                    npaths = len(set(m.group(1) for m in PATH_RE.finditer(o["text"])))
                    if npaths <= 1 and not (at & set(cr)) and o["stage"] not in at:
                        cands.append((k, "ATTRIB_STAGE", 5, "line says stage %s; creators %s" % (o["attrib"], ",".join(cr)), "%s:%d[%s]" % (o["file"], o["line"], o["role"])))
        elif not any(o["role"] == "tests" for o in v):
            if not exists_in_spec(k) and not arch[k]:
                par = created_or_parent(k)
                users = sorted({o["stage"] for o in v if o["stage"]})
                score = 8 if not par else 2
                if k.startswith(("focus/", "tools/", "app", "pyproject", "config/", "docs/execution")):
                    score += 1
                cands.append((k, "NOT_CREATED", score, "used by stages %s; no creator%s" % (",".join(users) or "-", "; parent %s created by %s" % (par, ",".join(creators[par])) if par else ""), refs(v)))
        if k.startswith("focus/") and cr and not arch[k]:
            p, inmap = k, False
            while "/" in p:
                p = os.path.dirname(p)
                if arch.get(p):
                    inmap = True
                    break
            if not inmap and k.count("/") >= 1:
                cands.append((k, "NOT_IN_ARCH", 4, "created by %s; not in 02_ARCHITECTURE module map" % ",".join(cr), refs(v, ("produces", "deliverable"), 3)))

    leaf = collections.defaultdict(set)
    for k in by:
        if k.startswith("focus/") and "<" not in k:
            leaf[k.rsplit("/", 1)[-1]].add(k)
    for name, ks in leaf.items():
        ks2 = {k for k in ks if creators[k] or arch[k]}
        if len(ks2) > 1:
            cands.append((name, "NEAR_DUP", 6, " | ".join("%s(cr %s)" % (k, ",".join(creators[k]) or "-") for k in sorted(ks2)), ""))

    fdefs = scan_functions()
    fby = collections.defaultdict(list)
    for name, mod, rel, i, text in fdefs:
        fby[name].append((mod, rel, i))
    nfunc = 0
    for name, v in fby.items():
        mods = sorted({m for m, r, i in v})
        if len(mods) > 1:
            nfunc += 1
            cands.append(("fn:" + name, "FUNC_MODULE", 6 + len(mods), "defined in " + " | ".join(mods), "; ".join("%s:%d(%s)" % (r, i, m) for m, r, i in v[:8])))
    with open(os.path.join(OUT, "functions.tsv"), "w", encoding="utf-8") as f:
        f.write("name\tmodule\tfile\tline\ttext\n")
        for row in fdefs:
            f.write("\t".join(str(x).replace("\t", " ") for x in row) + "\n")
    cands.sort(key=lambda c: (-c[2], c[1], c[0]))
    with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as f:
        f.write("identity\tkind\tscore\tdetail\trefs\n")
        for c in cands:
            f.write("\t".join(str(x) for x in c) + "\n")
    kinds = collections.Counter(c[1] for c in cands)
    print("occurrences=%d distinct=%d created=%d candidates=%d groups=%d %s" % (
        len(occ), len(by), len(created_any), len(cands), len({c[0] for c in cands}),
        " ".join("%s=%d" % kv for kv in sorted(kinds.items()))))


if __name__ == "__main__":
    main()
