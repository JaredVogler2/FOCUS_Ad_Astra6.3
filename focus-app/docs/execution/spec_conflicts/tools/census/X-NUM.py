#!/usr/bin/env python3
"""Census X-NUM: stated counts and totals across the specification.

Re-runnable with no arguments from any directory. Spec root from $SC_SPEC
(default the repository root). Writes occurrences.tsv and candidates.tsv
into the X-NUM unit directory (override with $SC_OUT); prints counts only.

An occurrence is "<number> [qualifier words] <countable noun>" (or "<number>-<noun>") on one line.
Identity = qualifier + normalized noun. Candidates: one identity stated with different numbers,
or a stated number differing from the count computed from the files (schema YAML, allowlist,
roles, policy bundles, CSVs, prompt and page files).
"""
import os, re, glob, json, csv, collections

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-NUM")))
os.makedirs(OUT, exist_ok=True)

INCLUDE = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts/*.md", "docs/reference/*.md",
           "docs/sql/00_SCHEMA_GUIDE.md", "schema/*.yaml", "schema/*.json", "schema/tables/*.yaml",
           "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/*.sql", "fixtures/policies/*.json",
           "fixtures/economics/*", "tools/*", ".github/workflows/*"]
SKIP_GENERATED = {"sql/programmability/01_append_only_triggers.sql", "sql/programmability/90_roles_and_grants.sql"}

WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
           "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
           "thirty": 30, "forty": 40, "fifty": 50}
NOUNS = ["tables", "table", "views", "view", "procedures", "procedure", "triggers", "trigger", "columns", "column",
         "schemas", "schema", "roles", "role", "keys", "key", "values", "settings", "setting", "datasets", "dataset",
         "feeds", "feed", "stages", "stage", "requirements", "requirement", "cases", "case", "operations",
         "reads", "commands", "tools", "constraints", "checks", "check", "codes", "code", "fixtures", "rows",
         "operators", "causes", "tests", "test", "pages", "page", "files", "file", "functions", "function",
         "domains", "domain", "decisions", "conflicts", "endpoints", "routes", "screens", "families", "dimensions",
         "components", "gates", "gate", "bundles", "bundle", "objects", "groups", "contracts", "contract",
         "invariants", "rules", "lessons", "entries", "categories", "states", "statuses", "measures", "attributes",
         "positions", "franchises", "teams", "weeks", "steps", "phases", "kinds", "reasons", "policies", "policy",
         "procs", "triggers", "modules", "packages", "scenarios", "vectors", "goldens", "items", "terms",
         "fields", "parameters", "outcomes", "classes", "levels", "tiers", "badges", "awards", "ratings",
         "metrics", "panels", "tabs", "cards", "operator", "customers", "carriers", "airlines", "aircraft",
         "workers", "jobs", "people", "persons", "mechanics", "shifts", "lanes", "validators", "projections",
         "sections", "headings", "manifests", "hashes", "signatures", "artifacts", "documents", "docs",
         "prompts", "sources", "producers", "receipts", "flags", "toggles", "variables", "env", "tasks"]
NOUN_RE = "|".join(sorted(set(NOUNS), key=len, reverse=True))
NUM_RE = r"(\d[\d,]*|" + "|".join(WORDNUM) + r")"
QUAL = r"((?:[A-Za-z_][A-Za-z0-9_./+-]*\s+){0,3}?)"
PAT = re.compile(r"(?<![\w.$#@:/-])" + NUM_RE + r"(?:\s+|-)" + QUAL + r"(" + NOUN_RE + r")\b", re.I)
STOPQ = {"the", "a", "an", "of", "more", "other", "new", "separate", "distinct", "additional", "and", "or",
         "same", "only", "all", "per", "to", "in", "at", "for", "with", "by", "from", "are", "is", "be"}
# lines that describe durations, sizes, versions and dates are noise
NOISE = re.compile(r"\b(\d+\s*(ms|s|sec|seconds|minutes|min|hours|h|days|d|weeks|months|years|bytes|KB|MB|GB|%)\b)")


def files():
    seen = []
    for pat in INCLUDE:
        for p in sorted(glob.glob(os.path.join(SPEC, pat))):
            rel = os.path.relpath(p, SPEC)
            if os.path.isfile(p) and "focus-app" not in rel.split(os.sep) and p not in seen and rel not in SKIP_GENERATED:
                seen.append(p)
    return seen


def lemma(n):
    n = n.lower()
    irregular = {"policies": "policy", "families": "family", "categories": "category", "statuses": "status",
                 "classes": "class", "people": "person", "persons": "person", "aircraft": "aircraft", "env": "env"}
    if n in irregular:
        return irregular[n]
    return n[:-1] if n.endswith("s") and not n.endswith("ss") else n


def actual_counts():
    import yaml
    a = {}
    tabs = []
    for p in sorted(glob.glob(os.path.join(SPEC, "schema/tables/*.yaml"))):
        d = yaml.safe_load(open(p, encoding="utf-8")) or {}
        for t in d.get("tables", []) or []:
            tabs.append(t)
    a["table"] = len(tabs)
    a["column"] = sum(len(t.get("columns") or []) for t in tabs)
    by_schema = collections.Counter(t["name"].split(".")[0] for t in tabs)
    for s, n in by_schema.items():
        a[s.lower() + " table"] = n
    by_kind = collections.Counter(str(t.get("kind")) for t in tabs)
    for k, n in by_kind.items():
        a[k.lower() + " table"] = n
    try:
        al = json.load(open(os.path.join(SPEC, "schema/object_allowlist.json")))
        a["app table"] = len(al.get("app_tables", []))
        a["landing table"] = len(al.get("landing_tables", []))
        a["source table"] = len(al.get("source_tables", []))
        prog = list(al.get("programmability", {}))
        a["programmability object"] = len(prog)
        short = [x.split(".")[-1] for x in prog]
        a["trigger"] = sum(1 for x in short if x.startswith("TR_"))
        a["procedure"] = sum(1 for x in short if x.startswith("usp_"))
        a["stored procedure"] = a["procedure"]
        a["view"] = sum(1 for x in short if x.startswith("v") and x[1:2].isupper())
        a["function"] = sum(1 for x in short if x.startswith("ufn_"))
        for sch in ("focus", "gridiron"):
            sp = [x.split(".")[-1] for x in prog if x.startswith(sch + ".")]
            a[sch + " trigger"] = sum(1 for x in sp if x.startswith("TR_"))
            a[sch + " procedure"] = sum(1 for x in sp if x.startswith("usp_"))
            a[sch + " view"] = sum(1 for x in sp if x.startswith("v") and x[1:2].isupper())
    except Exception:
        pass
    try:
        fs = yaml.safe_load(open(os.path.join(SPEC, "schema/focus_schema.yaml"), encoding="utf-8"))
        a["schema"] = len(fs.get("schemas") or [])
        a["domain"] = len(fs.get("domains") or [])
    except Exception:
        pass
    try:
        r = yaml.safe_load(open(os.path.join(SPEC, "schema/roles.yaml"), encoding="utf-8"))
        a["role"] = len(r.get("roles") or {})
        a["database role"] = a["role"]
    except Exception:
        pass
    total = 0
    for p in sorted(glob.glob(os.path.join(SPEC, "fixtures/policies/*.json"))):
        j = json.load(open(p, encoding="utf-8"))
        n = len(j.get("values") or {})
        total += n
        a["bundle:" + os.path.basename(p)[:-5]] = n
        for k in ("open_decisions", "decided_decisions"):
            if j.get(k) is not None:
                a[k.replace("_", " ")[:-1] + ":" + os.path.basename(p)[:-5]] = len(j[k])
    a["policy key (all bundles)"] = total
    a["stage"] = len(glob.glob(os.path.join(SPEC, "prompts/[0-9][0-9]_*.md")))
    a["prompt"] = a["stage"]
    a["reference page"] = len(glob.glob(os.path.join(SPEC, "docs/reference/[0-9][0-9]_*.md")))
    a["sql test"] = len(glob.glob(os.path.join(SPEC, "sql/tests/*.sql")))
    a["test file"] = a["sql test"]
    a["programmability file"] = len(glob.glob(os.path.join(SPEC, "sql/programmability/*.sql")))
    a["seed file"] = len(glob.glob(os.path.join(SPEC, "sql/seed/*.sql")))
    a["ddl file"] = len(glob.glob(os.path.join(SPEC, "sql/ddl/*.sql")))
    for p in sorted(glob.glob(os.path.join(SPEC, "fixtures/economics/*.csv"))):
        with open(p, encoding="utf-8") as f:
            rows = [r for r in csv.reader(f) if r and not r[0].startswith("#")]
        a["csv rows:" + os.path.basename(p)] = max(0, len(rows) - 1)
    return a


ALIASES = {  # identity (qualifier noun) -> actual-count key
    "table": "table", "column": "column", "schema": "schema", "role": "role", "database role": "role",
    "trigger": "trigger", "procedure": "procedure", "stored procedure": "procedure", "view": "view",
    "function": "function", "stage": "stage", "prompt": "stage", "stage prompt": "stage",
    "reference page": "reference page", "app table": "app table", "landing table": "landing table",
    "source table": "source table", "focus table": "focus table", "gridiron table": "gridiron table",
    "focus_stage table": "focus_stage table", "web_app table": "web_app table", "ie787 table": "ie787 table",
    "sql test": "sql test", "domain": "domain", "schema domain": "domain", "policy key": "policy key (all bundles)",
    "existing source table": "source table", "source contract": "web_app table", "verified source contract": "web_app table",
    "landing feed table": "landing table", "append-only trigger": "trigger", "immutability trigger": "trigger",
    "focus view": "focus view", "gridiron view": "gridiron view", "focus procedure": "focus procedure",
    "gridiron procedure": "gridiron procedure", "focus trigger": "focus trigger", "gridiron trigger": "gridiron trigger",
    "programmability object": "programmability object", "database object": "programmability object",
}


def main():
    acts = actual_counts()
    occ = []
    for p in files():
        rel = os.path.relpath(p, SPEC)
        try:
            lines = open(p, encoding="utf-8").read().split("\n")
        except Exception:
            continue
        for i, line in enumerate(lines, 1):
            for m in PAT.finditer(line):
                raw, qual, noun = m.group(1), m.group(2), m.group(3)
                num = WORDNUM.get(raw.lower()) if raw.lower() in WORDNUM else int(raw.replace(",", ""))
                if raw[0].isdigit() and len(raw.replace(",", "")) == 4 and 1900 <= num <= 2100:
                    continue  # a year
                q = [w.lower().strip(".,;:()`*") for w in qual.split()]
                q = [w for w in q if w and w not in STOPQ]
                if any(re.fullmatch(r"\d+", w) for w in q):
                    continue
                ident = (" ".join(q) + " " + lemma(noun)).strip()
                occ.append((ident, num, rel, i, line.strip()[:300]))
    with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as f:
        f.write("identity\tvalue\tfile\tline\ttext\n")
        for o in occ:
            f.write("\t".join(str(x).replace("\t", " ") for x in o) + "\n")
    groups = collections.defaultdict(list)
    for o in occ:
        groups[o[0]].append(o)
    cands = []
    for ident, os_ in groups.items():
        vals = sorted({o[1] for o in os_})
        key = ALIASES.get(ident)
        act = acts.get(key) if key else None
        mism = [v for v in vals if act is not None and v != act]
        if len(vals) > 1 or mism:
            score = len(vals) + (2 if mism else 0)
            cands.append((score, ident, vals, act, os_))
    cands.sort(key=lambda c: (-c[0], c[1]))
    with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as f:
        f.write("group\tidentity\tstated_values\tactual\tvalue\tfile\tline\ttext\n")
        for gi, (score, ident, vals, act, os_) in enumerate(cands, 1):
            for o in sorted(os_, key=lambda o: (o[1], o[2], o[3])):
                f.write("\t".join(str(x).replace("\t", " ") for x in
                                  (gi, ident, "/".join(map(str, vals)), act if act is not None else "", o[1], o[2], o[3], o[4])) + "\n")
    with open(os.path.join(OUT, "actuals.json"), "w", encoding="utf-8") as f:
        json.dump(acts, f, indent=1, sort_keys=True)
    print("files scanned: %d" % len(files()))
    print("occurrences: %d" % len(occ))
    print("distinct identities: %d" % len(groups))
    print("candidate groups: %d (with actual-count mismatch: %d)" % (len(cands), sum(1 for c in cands if c[3] is not None and any(v != c[3] for v in c[2]))))


if __name__ == "__main__":
    main()
