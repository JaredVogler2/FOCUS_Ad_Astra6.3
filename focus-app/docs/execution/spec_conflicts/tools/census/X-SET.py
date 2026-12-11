#!/usr/bin/env python3
"""Census X-SET: deployment settings and environment variables across the specification.

Re-runnable with no arguments. Spec root from $SC_SPEC (default the repository root).
Writes occurrences.tsv and candidates.tsv into the X-SET unit directory; prints counts only.
"""
import os, re, glob, json, collections

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-SET")))
os.makedirs(OUT, exist_ok=True)

INCLUDE = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts/*.md", "docs/reference/*.md",
           "docs/sql/00_SCHEMA_GUIDE.md", "schema/*.yaml", "schema/*.json", "schema/tables/*.yaml",
           "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/*.sql", "fixtures/policies/*.json",
           "fixtures/economics/*", "tools/*", ".github/workflows/*"]
PLATFORM = ["PORT", "VCAP_APPLICATION", "VCAP_SERVICES", "RSTUDIO_PRODUCT", "CONNECT_CONTENT_GUID",
            "CONNECT_SERVER", "SQLCMD", "VERBOSE", "MSSQL_SA_PASSWORD", "ACCEPT_EULA", "PYTHONHASHSEED", "SC_SPEC"]
# tokens that look like FOCUS_* but are not settings: signature domains, CSRF/cursor domains, DB default name
NOT_SETTING = {"FOCUS_PLAN_V1", "FOCUS_DISPLAY_V1", "FOCUS_CSRF_V1", "FOCUS_CURSOR_V1", "FOCUS_VERIFY"}
NOT_SETTING_PREFIX = ("FOCUS_SOL_TESTING2", "FOCUS_FN_", "FOCUS_GR_", "FOCUS_STG_")


def files():
    seen = []
    for pat in INCLUDE:
        for p in sorted(glob.glob(os.path.join(SPEC, pat))):
            if os.path.isfile(p) and "focus-app" not in p and p not in seen:
                seen.append(p)
    return seen


def table_names():
    import yaml
    names = set()
    for p in glob.glob(os.path.join(SPEC, "schema/tables/*.yaml")):
        d = yaml.safe_load(open(p, encoding="utf-8")) or {}
        for t in d.get("tables", []) or []:
            n = str(t.get("name", ""))
            names.add(n.split(".")[-1])
    return names


TABLES = table_names()
TOK = re.compile(r"(?<![A-Za-z0-9_.])(FOCUS_[A-Z0-9_]*[A-Z0-9])(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])\$?\{?(" +
                 "|".join(PLATFORM) + r")\b")


def is_setting(name, line, pos):
    if name in NOT_SETTING or name.startswith(NOT_SETTING_PREFIX) or name in TABLES:
        return False
    if name.endswith("_") or name == "FOCUS_":
        return False
    return True


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else None


def split_multi(cell):
    # "`FOCUS_BIND` / `FOCUS_PORT`", "FOCUS_SQL_HOST, FOCUS_SQL_PORT" -> names in order
    return re.findall(r"FOCUS_[A-Z0-9_]*[A-Z0-9]", cell)


def split_vals(cell, n):
    if n <= 1:
        return [cell]
    parts = [p.strip() for p in re.split(r"\s+/\s+|,\s+(?![^()]*\))", cell)]
    return parts if len(parts) == n else [cell] * n


def norm(v):
    v = v.replace("`", "").strip().lower()
    v = re.sub(r"\s+", " ", v)
    return v


CHOICE = re.compile(r"`([a-z_0-9]+)`")


def choices(text):
    t = text
    m = re.findall(r"\b([a-z_]+(?:\s*\\?\|\s*[a-z_]+)+)\b", t.replace("`", ""))
    out = set()
    for g in m:
        out |= {x.strip() for x in re.split(r"\\?\|", g)}
    m2 = re.findall(r"`([a-z_0-9]+)`(?:\s*(?:,|or)\s*`([a-z_0-9]+)`)+", t)
    if m2:
        out |= set(CHOICE.findall(t))
    return sorted(out)


def secret_flag(text):
    t = text.lower()
    if re.search(r"\|\s*(yes|password: yes|key ref: yes|credential ref: yes)\s*\|?\s*$", t) or "`secret`" in t or "is a secret" in t or "(secret)" in t:
        return "yes"
    if re.search(r"\|\s*no\s*\|?\s*$", t):
        return "no"
    return ""


def main():
    occ = []
    lists = collections.defaultdict(dict)  # list name -> {setting: (file,line,default,choices,secret,text)}
    for p in files():
        rel = os.path.relpath(p, SPEC)
        try:
            lines = open(p, encoding="utf-8").read().splitlines()
        except UnicodeDecodeError:
            continue
        section = ""
        for i, line in enumerate(lines, 1):
            if line.startswith("#"):
                section = line.strip("# ").strip()
            names = []
            for m in TOK.finditer(line):
                n = m.group(1) or m.group(2)
                if m.group(1) and not is_setting(n, line, m.start()):
                    continue
                if n not in names:
                    names.append(n)
            if not names:
                continue
            c = cells(line)
            listname = ""
            if rel == "docs/reference/03_POLICY_REGISTRY.md" and section.startswith("7."):
                listname = "REGISTRY_S7"
            elif rel == "prompts/03_RUNTIME_HOST_AND_SECURITY.md" and section.startswith("4.2"):
                listname = "P03_S4.2"
            row_names = split_multi(c[0]) if c and c[0] and "FOCUS_" in c[0] else []
            for n in names:
                default = allowed = secret = ""
                kind = "mention"
                if n in row_names and c and len(c) >= 3:
                    kind = "row"
                    k = row_names.index(n)
                    default = split_vals(c[1], len(row_names))[k]
                    rest = " | ".join(c[2:])
                    allowed = ",".join(choices(rest))
                    secret = secret_flag(line)
                    if listname:
                        lists[listname][n] = (rel, i, default, allowed, secret, line.strip())
                else:
                    m = re.search(re.escape(n) + r"=([^\s`;)]+)", line)
                    if m:
                        kind = "assign"
                        default = m.group(1)
                    elif re.search(r"\$\{" + re.escape(n) + r":-([^}]*)\}", line):
                        kind = "shell_default"
                        default = re.search(r"\$\{" + re.escape(n) + r":-([^}]*)\}", line).group(1)
                    if "obsolete" in line.lower() or "removed" in line.lower():
                        kind += "+obsolete_ctx"
                occ.append((n, kind, listname, default, allowed, secret, rel, i, section[:60],
                            line.strip().replace("\t", " ")[:400]))
    with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as f:
        f.write("identity\tkind\tlist\tdefault\tallowed\tsecret\tfile\tline\tsection\ttext\n")
        for o in occ:
            f.write("\t".join(str(x) for x in o) + "\n")

    # candidates
    cands = collections.defaultdict(list)
    reg, p03 = lists["REGISTRY_S7"], lists["P03_S4.2"]
    obsolete_named = {o[0] for o in occ if "obsolete" in o[1]}
    allnames = sorted({o[0] for o in occ})
    focus_names = [n for n in allnames if n.startswith("FOCUS_")]
    for n in sorted(set(reg) | set(p03)):
        a, b = reg.get(n), p03.get(n)
        if a and b:
            if norm(a[2]) != norm(b[2]):
                cands[n].append(("DEFAULT_DIFF", f"registry={a[2]!r} p03={b[2]!r}", f"{a[0]}:{a[1]}", f"{b[0]}:{b[1]}"))
            if a[3] and b[3] and set(a[3].split(",")) != set(b[3].split(",")):
                cands[n].append(("CHOICES_DIFF", f"registry={a[3]} p03={b[3]}", f"{a[0]}:{a[1]}", f"{b[0]}:{b[1]}"))
            if (a[4] == "yes") != (b[4] == "yes"):
                cands[n].append(("SECRET_DIFF", f"registry={a[4] or '-'} p03={b[4] or '-'}", f"{a[0]}:{a[1]}", f"{b[0]}:{b[1]}"))
        elif a:
            cands[n].append(("ONLY_IN_REGISTRY", "absent from prompt 03 §4.2", f"{a[0]}:{a[1]}", "prompts/03_RUNTIME_HOST_AND_SECURITY.md §4.2"))
        else:
            cands[n].append(("ONLY_IN_P03", "absent from registry §7", "docs/reference/03_POLICY_REGISTRY.md §7", f"{b[0]}:{b[1]}"))
    for n in focus_names:
        if n in reg or n in p03:
            continue
        where = [f"{o[6]}:{o[7]}" for o in occ if o[0] == n]
        if n in obsolete_named:
            cands[n].append(("OBSOLETE_ONLY", "named only as obsolete/removed (check every use agrees)", where[0], ";".join(where[1:6])))
        else:
            cands[n].append(("USED_NOT_LISTED", f"{len(where)} occurrences, in neither settings list", where[0], ";".join(where[1:6])))
    # every non-list occurrence that states a value: compare with list default
    for o in occ:
        n, kind, lst, default = o[0], o[1], o[2], o[3]
        if lst or not default or n not in reg and n not in p03:
            continue
        ref = reg.get(n) or p03.get(n)
        if kind.startswith("row") and norm(default) != norm(ref[2]):
            cands[n].append(("ROW_DEFAULT_DIFF", f"{default!r} vs list {ref[2]!r}", f"{o[6]}:{o[7]}", f"{ref[0]}:{ref[1]}"))
        if kind.startswith("assign"):
            vals = choices((reg.get(n) or ("",) * 6)[5] + " " + (p03.get(n) or ("",) * 6)[5])
            if vals and default.strip("\"'") not in vals and not default.startswith("$"):
                cands[n].append(("ASSIGNED_VALUE_NOT_ALLOWED", f"{default!r} not in {vals}", f"{o[6]}:{o[7]}", f"{ref[0]}:{ref[1]}"))
    # platform vars named outside the platform list of prompt 03
    for n in PLATFORM:
        where = [f"{o[6]}:{o[7]}" for o in occ if o[0] == n]
        if where:
            cands[n].append(("PLATFORM_VAR", f"{len(where)} occurrences", where[0], ";".join(where[1:6])))
    # stated counts of settings
    for o in occ:
        m = re.search(r"\b(\d+)\s+(?:deployment\s+)?settings\b", o[9])
        if m:
            cands["COUNT"].append(("STATED_COUNT", f"stated {m.group(1)}; registry rows names={len(reg)} p03 names={len(p03)}", f"{o[6]}:{o[7]}", ""))
    order = sorted(cands, key=lambda k: (-len(cands[k]), k))
    with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as f:
        f.write("identity\tcheck\tdetail\tside_a\tside_b\n")
        for k in order:
            for c in cands[k]:
                f.write("\t".join([k, *c]) + "\n")
    print(f"files={len(files())} occurrences={len(occ)} distinct={len(allnames)} "
          f"registry_s7_names={len(reg)} p03_names={len(p03)} candidate_groups={len(cands)} "
          f"candidate_rows={sum(len(v) for v in cands.values())}")


if __name__ == "__main__":
    main()
