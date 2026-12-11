#!/usr/bin/env python3
"""Census X-API: HTTP operations, commands, MCP tools/resources, UI view ids, error codes and counts.

Re-runnable with no arguments from any directory. Spec root from $SC_SPEC
(default the repository root). Writes occurrences.tsv and candidates.tsv into the
X-API unit directory ($SC_OUT overrides). Prints only counts.

Identity kinds
  OP     operation name (get_*/list_*/create_*/cancel_run) - attrs: path, method, grants (when on the same table row)
  PATH   /api/v1 path (normalized: no /api/v1 prefix, no query, {param} kept) - attrs: method, ctx (registry|read|cmd|text)
  VIEW   UI view id (FOCUS ids of 11 §11.3, gridiron-*) - attrs: group (when in a table row naming a group)
  CODE   UPPER_SNAKE code next to an HTTP status (e.g. 409 `STALE_VERSION`) - attrs: http
  MCP    focus:// resource or template
  COUNT  "<n> operations|views|read operations|GET operations|tools" statements - attrs: n, noun
  KIND   worker-run kind next to a role (`schedule` / app) - attrs: role
"""
import os, re, glob, collections

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-API")))
os.makedirs(OUT, exist_ok=True)

INCLUDE = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts/*.md", "docs/reference/*.md",
           "docs/sql/00_SCHEMA_GUIDE.md", "schema/*.yaml", "schema/*.json", "schema/tables/*.yaml",
           "sql/programmability/*.sql", "sql/tests/*.sql", "sql/seed/*", "fixtures/policies/*.json",
           "fixtures/economics/*", "tools/*", ".github/workflows/*"]
GENERATED = ("sql/programmability/01_append_only_triggers.sql", "sql/programmability/90_roles_and_grants.sql")


def files():
    out = []
    for pat in INCLUDE:
        for p in sorted(glob.glob(os.path.join(SPEC, pat))):
            rel = os.path.relpath(p, SPEC)
            if os.path.isfile(p) and "focus-app" not in rel and rel not in out:
                out.append(rel)
    return out


OPNAME = re.compile(r"(?<![A-Za-z0-9_.])((?:get|list|create)_[a-z][a-z0-9_]*[a-z0-9]|cancel_run)(?![A-Za-z0-9_(])")
NOT_OP = {"create_app", "create_league", "create_season", "create_fixtures", "create_connection", "get_run_view",
          "get_player_card"}
PATHTOK = re.compile(r"(?:(GET|POST)\s+)?`?(?:/api/v1)?(/(?:gridiron|sim|team-lead|shiftbook|myday|gantt|turnover|"
                     r"workforce|capacity|budget|shortages|quality|commitments|economics|scenarios|performance|"
                     r"disruption-claims|recognition|progression|arena|development|history|twin|explanations|context|"
                     r"plans|runs|pipeline-runs|source-runs|objective|criticality|readiness-gaps|fleet|aircraft|jobs|"
                     r"standards|ie-reviews|schedule-runs|amendments|excusal-decisions|reported-observations|"
                     r"dispatch-checks)(?:/[A-Za-z0-9_{}*.-]+)*)(\?[A-Za-z0-9_&=.,-]*)?`?")
CODE_HTTP = re.compile(r"\b([1-5][0-9]{2})\s+`([A-Z][A-Z0-9_]{2,})`")
CODE_LIST = re.compile(r"`([A-Z][A-Z0-9_]{3,})`")
MCPRES = re.compile(r"focus://[A-Za-z0-9_{}/.-]+")
COUNT = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+"
                   r"(?:FOCUS\s+|read\s+|GET\s+|operational\s+|supplementary\s+|Gridiron\s+|`gridiron-\*`\s+)?"
                   r"(operations|views|tools|panels|view modules|commands)\b", re.I)
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12}
KINDROLE = re.compile(r"`([a-z_]+)`\s*/\s*(app|evaluator|signer|source|stager|gridiron|retention)\b")
VIEWTOK = re.compile(r"`(gridiron-[a-z]+|[a-z]+(?:-[a-z]+)?)`")


def norm_path(p):
    p = p.rstrip(".,;:)`")
    p = re.sub(r"\{[^}]*\}", "{}", p)
    return p


def cells(line):
    s = line.strip()
    return [c.strip() for c in s.strip("|").split("|")] if s.startswith("|") else None


def main():
    occ = []          # (kind, identity, attrs dict, file, line, text)
    lines_of = {}
    for rel in files():
        try:
            text = open(os.path.join(SPEC, rel), encoding="utf-8").read()
        except UnicodeDecodeError:
            continue
        lines = text.splitlines()
        lines_of[rel] = lines
        section = ""
        for i, line in enumerate(lines, 1):
            if line.startswith("#"):
                section = line.strip("# ").strip()
            row = cells(line)
            gen = rel in GENERATED
            # operations
            for m in OPNAME.finditer(line):
                name = m.group(1)
                if name in NOT_OP:
                    continue
                attrs = {"section": section[:40]}
                if row and re.search(r"(?:^|[`| ])(?:GET |POST )?`?/[a-z]", row[0] + " " + (row[1] if len(row) > 1 else "")):
                    paths = [norm_path(pm.group(2)) for c in row[:2] for pm in PATHTOK.finditer(c)]
                    meth = re.findall(r"\b(GET|POST)\b", line)
                    if paths:
                        attrs["path"] = paths[0]
                    if meth:
                        attrs["method"] = meth[0]
                occ.append(("OP", name, attrs, rel, i, line))
            # paths
            if not gen:
                for pm in PATHTOK.finditer(line):
                    raw = pm.group(2)
                    if raw.startswith("/sim") and "/api/v1/sim" not in line and "sim/*" not in line:
                        continue
                    if "focus/" in line[max(0, pm.start() - 7):pm.start() + 1]:
                        continue
                    pre = line[max(0, pm.start() - 1):pm.start()]
                    if pre.isalnum() or pre in "._-":
                        continue
                    p = norm_path(raw)
                    isread = bool(re.search(r"Reads?\b|Drill-downs|drill", line)) or (
                        row is not None and rel in ("docs/reference/11_UI_AND_API.md", "prompts/27_OPERATIONAL_DASHBOARDS.md")
                        and re.search(r"Supplementary", section)) or (row is not None and "#" in line and "views" in section.lower())
                    attrs = {"method": pm.group(1) or "", "query": (pm.group(3) or "")[1:],
                             "ctx": "reads" if isread else ("row" if row else "text")}
                    occ.append(("PATH", p, attrs, rel, i, line))
            # codes with HTTP status
            for cm in CODE_HTTP.finditer(line):
                occ.append(("CODE", cm.group(2), {"http": cm.group(1)}, rel, i, line))
            # MCP resources
            for mm in MCPRES.finditer(line):
                occ.append(("MCP", mm.group(0).rstrip(".,;`)"), {}, rel, i, line))
            # counts
            for cm in COUNT.finditer(line):
                n = cm.group(1).lower()
                n = WORDS.get(n, n)
                occ.append(("COUNT", cm.group(2).lower(), {"n": str(n), "phrase": cm.group(0)}, rel, i, line))
            # worker kinds with roles
            for km in KINDROLE.finditer(line):
                occ.append(("KIND", km.group(1), {"role": km.group(2)}, rel, i, line))
    # view ids: the FOCUS list of 11 §11.3 plus gridiron-*
    ref = lines_of.get("docs/reference/11_UI_AND_API.md", [])
    focus_views, view_group = [], {}
    in_vc = False
    for line in ref:
        if line.startswith("### 11.3"):
            in_vc = True
            continue
        if in_vc and line.startswith("## "):
            break
        row = cells(line)
        if in_vc and row and len(row) == 2 and row[0] not in ("Group", "---"):
            for v in re.findall(r"`([a-z-]+)`", row[1]):
                focus_views.append(v)
                view_group[v] = row[0]
    gr_views = set()
    for rel, lines in lines_of.items():
        for i, line in enumerate(lines, 1):
            for v in re.findall(r"(?<![A-Za-z0-9_/.-])(gridiron-(?:league|schedule|standings|team|game|player|"
                                r"leaders|about|[a-z]+))(?![A-Za-z0-9_-])", line):
                if v in ("gridiron-sim", "gridiron-calibrate", "gridiron-ratings", "gridiron-week", "gridiron-v1",
                         "gridiron-common", "gridiron-field", "gridiron-demo"):
                    continue
                if "`" + v in line or "gridiron-" + v[9:] + "`" in line:
                    gr_views.add(v)
                    occ.append(("VIEW", v, {}, rel, i, line))
            if rel.startswith(("prompts/", "docs/reference/")):
                for v in VIEWTOK.findall(line):
                    if v in view_group and ("view" in line.lower() or "(`" + v + "`)" in line or cells(line)):
                        occ.append(("VIEW", v, {"group": view_group[v]} if rel.endswith("11_UI_AND_API.md") else {},
                                    rel, i, line))

    # ---- registry: operation rows of 11 §6-7 and 12 §13 ----
    registry = {}   # name -> (method, path, file, line)
    for rel in ("docs/reference/11_UI_AND_API.md", "docs/reference/12_GRIDIRON.md"):
        sec = ""
        for i, line in enumerate(lines_of.get(rel, []), 1):
            if line.startswith("#"):
                sec = line
            row = cells(line)
            if not row:
                continue
            if rel.endswith("11_UI_AND_API.md") and not re.match(r"#+ (6|7\.\d)", sec):
                continue
            if rel.endswith("12_GRIDIRON.md") and not sec.startswith("## 13"):
                continue
            ops = [m.group(1) for c in row for m in OPNAME.finditer(c) if m.group(1) not in NOT_OP]
            paths = [norm_path(pm.group(2)) for c in row for pm in PATHTOK.finditer(c)]
            if ops and paths:
                meth = "POST" if (row[0] == "POST" or "POST" in row[0]) else "GET"
                registry[ops[0]] = (meth, paths[0], rel, i)
    reg_paths = {(m, p) for (m, p, _, _) in registry.values()}
    reg_path_only = {p for (_, p) in reg_paths}
    nonapi = {"/context"}  # public operation; non-API routes are not under these prefixes

    # ---- write occurrences ----
    with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as f:
        f.write("kind\tidentity\tattrs\tfile\tline\ttext\n")
        for k, ident, attrs, rel, i, line in occ:
            a = ";".join(f"{x}={y}" for x, y in sorted(attrs.items()) if y)
            f.write(f"{k}\t{ident}\t{a}\t{rel}\t{i}\t{line.strip()[:300]}\n")

    # ---- candidates ----
    cand = []   # (group, score, kind, identity, detail, places)
    by = collections.defaultdict(list)
    for o in occ:
        by[(o[0], o[1])].append(o)
    # 1. one operation with different paths / methods
    for (k, ident), os_ in by.items():
        if k != "OP":
            continue
        paths = {o[2].get("path") for o in os_ if o[2].get("path")}
        meths = {o[2].get("method") for o in os_ if o[2].get("method")}
        if len(paths) > 1 or len(meths) > 1:
            cand.append(("OP_ATTR", len(paths) + len(meths), k, ident, f"paths={sorted(paths)} methods={sorted(meths)}",
                         [f"{o[3]}:{o[4]}" for o in os_ if o[2].get("path") or o[2].get("method")]))
        if ident not in registry and not ident.startswith(("get_gridiron", "list_gridiron")):
            cand.append(("OP_UNREGISTERED", len(os_), k, ident, "operation name used but not in 11 §6-7 / 12 §13",
                         [f"{o[3]}:{o[4]}" for o in os_]))
    # 2. paths used but not registered
    for (k, ident), os_ in by.items():
        if k != "PATH":
            continue
        if ident in reg_path_only or ident in nonapi or ident.startswith("/sim") or ident.endswith("/*") \
                or ident.endswith("/"):
            continue
        cand.append(("PATH_UNREGISTERED", len(os_), k, ident, "path used but not in the registry tables",
                     [f"{o[3]}:{o[4]}" for o in os_]))
    # 2b. method mismatch: a path used with a method the registry does not give it
    for (k, ident), os_ in by.items():
        if k != "PATH":
            continue
        regm = {m for (m, p) in reg_paths if p == ident}
        bad = [o for o in os_ if o[2]["method"] and regm and o[2]["method"] not in regm]
        if bad:
            cand.append(("PATH_METHOD", len(bad), k, ident, f"registry methods {sorted(regm)}",
                         [f"{o[3]}:{o[4]} {o[2]['method']}" for o in bad]))
    # 3. registered operations no view reads (listed but never used)
    used_paths = {o[1] for o in occ if o[0] == "PATH" and o[2]["ctx"] == "reads"}
    for name, (m, p, rel, i) in registry.items():
        if m == "GET" and p not in used_paths and not p.startswith("/gridiron"):
            cand.append(("OP_NO_VIEW", 1, "OP", name, f"GET {p} is read by no view (Reads lists)", [f"{rel}:{i}"]))
    # 4. codes with different HTTP statuses
    for (k, ident), os_ in by.items():
        if k != "CODE":
            continue
        st = {o[2]["http"] for o in os_}
        if len(st) > 1:
            cand.append(("CODE_HTTP", len(st), k, ident, f"http={sorted(st)}", [f"{o[3]}:{o[4]} {o[2]['http']}" for o in os_]))
    # 4b. HTTP error codes used anywhere but missing from 11 §5.2 list
    errlist = set()
    for line in ref:
        pass
    txt = "\n".join(ref)
    m52 = re.search(r"### 5\.2 Errors(.*?)### 5\.3", txt, re.S)
    if m52:
        errlist = set(CODE_LIST.findall(m52.group(1)))
    gr_txt = "\n".join(lines_of.get("docs/reference/12_GRIDIRON.md", []))
    m13 = re.search(r"## 13\. API(.*?)## 14\.", gr_txt, re.S)
    if m13:
        errlist |= set(CODE_LIST.findall(m13.group(1)))
    for (k, ident), os_ in by.items():
        if k != "CODE" or ident in errlist or ident.endswith("_NOT_FOUND"):
            continue
        if any(o[2]["http"] in ("400", "401", "403", "405", "409", "413", "415", "422", "503") for o in os_):
            cand.append(("CODE_NOT_IN_52", len(os_), k, ident, "HTTP error code not in 11 §5.2 / 12 §13",
                         [f"{o[3]}:{o[4]} {o[2]['http']}" for o in os_]))
    # 5. MCP resources stated in different places
    mcp_places = collections.defaultdict(set)
    for o in occ:
        if o[0] == "MCP":
            mcp_places[o[1]].add(o[3])
    for r, fs in mcp_places.items():
        if not any(x.endswith("11_UI_AND_API.md") for x in fs):
            cand.append(("MCP_UNLISTED", 1, "MCP", r, "resource not in 11 §8", sorted(fs)))
    # 6. counts versus actual
    actual = {
        "focus_views": len(focus_views),
        "gridiron_views": len({v for v in gr_views if v in ("gridiron-league", "gridiron-schedule", "gridiron-standings",
                                                             "gridiron-team", "gridiron-game", "gridiron-player",
                                                             "gridiron-leaders", "gridiron-about")}),
        "gridiron_ops": sum(1 for n in registry if "gridiron" in n),
        "focus_ops": sum(1 for n in registry if "gridiron" not in n),
        "focus_commands": sum(1 for (m, p, r, i) in registry.values() if m == "POST"),
        "focus_reads": sum(1 for n, (m, p, r, i) in registry.items() if m == "GET" and "gridiron" not in n),
    }
    for o in occ:
        if o[0] != "COUNT":
            continue
        n, noun, line = o[2]["n"], o[1], o[5]
        exp = None
        if noun.startswith("view") and "gridiron" in line.lower() and re.search(r"\beight\b|\b8\b", o[2]["phrase"]):
            exp = actual["gridiron_views"]
        elif noun == "operations" and "gridiron" in line.lower():
            exp = actual["gridiron_ops"]
        elif noun.startswith("view") and ("24" == n or "FOCUS" in o[2]["phrase"]):
            exp = actual["focus_views"]
        if exp is not None and str(exp) != str(n):
            cand.append(("COUNT", 1, "COUNT", f"{noun}:{n}", f"stated {n}, recomputed {exp}", [f"{o[3]}:{o[4]}"]))
    # 7. worker kind with different roles
    for (k, ident), os_ in by.items():
        if k != "KIND":
            continue
        roles = {o[2]["role"] for o in os_}
        if len(roles) > 1:
            cand.append(("KIND_ROLE", len(roles), k, ident, f"roles={sorted(roles)}", [f"{o[3]}:{o[4]}" for o in os_]))
    # worker kinds named by commands vs WorkerRun.Kind enumeration in the YAML
    kinds_yaml = set()
    for line in lines_of.get("schema/tables/03_focus_control.yaml", []):
        mm = re.match(r"\s*- Kind varchar\(\d+\) NOT NULL \| (.*)", line)
        if mm and not kinds_yaml:
            kinds_yaml = {w.strip(" .") for w in mm.group(1).split(",")}
    for (k, ident), os_ in by.items():
        if k == "KIND" and kinds_yaml and ident not in kinds_yaml:
            cand.append(("KIND_NOT_IN_YAML", len(os_), k, ident, "worker kind absent from WorkerRun.Kind list",
                         [f"{o[3]}:{o[4]}" for o in os_]))

    # 8. per-view read/command lists: 11 §12-13 versus prompt 27 §6
    def view_ops(rel, head_re, table_head):
        res = collections.defaultdict(set)
        cur = None
        insec = False
        for line in lines_of.get(rel, []):
            if line.startswith("#"):
                m = re.search(r"\(`([a-z-]+)`\)", line)
                cur = m.group(1) if (m and re.match(head_re, line)) else None
                insec = bool(re.match(table_head, line))
                continue
            row = cells(line)
            if insec and row and len(row) > 2:
                m = re.search(r"\(`([a-z-]+)`\)", row[0])
                if m:
                    for c in row[1:3]:
                        for pm in PATHTOK.finditer(c):
                            res[m.group(1)].add(((pm.group(1) or "GET"), norm_path(pm.group(2))))
                continue
            if cur:
                for pm in PATHTOK.finditer(line):
                    meth = pm.group(1) or ("POST" if re.search(r"POST\s*`?$", line[:pm.start()].rstrip("` ")) else "GET")
                    res[cur].add((meth, norm_path(pm.group(2))))
        return res
    v11 = view_ops("docs/reference/11_UI_AND_API.md", r"### 12\.", r"## 13")
    v27 = view_ops("prompts/27_OPERATIONAL_DASHBOARDS.md", r"### 6\.", r"### 6\.18")
    for v in sorted(set(v11) | set(v27)):
        a = {p for m, p in v11.get(v, set())}
        b = {p for m, p in v27.get(v, set())}
        if a != b:
            cand.append(("VIEW_READS", len(a ^ b), "VIEW", v, f"11 only={sorted(a - b)} 27 only={sorted(b - a)}",
                         ["docs/reference/11_UI_AND_API.md", "prompts/27_OPERATIONAL_DASHBOARDS.md"]))
        for m, p in v11.get(v, set()) | v27.get(v, set()):
            if p not in reg_path_only and not p.startswith("/runs/"):
                cand.append(("VIEW_READS_UNREGISTERED", 2, "VIEW", v, f"{m} {p} not in registry", []))

    cand.sort(key=lambda c: (-c[1], c[0], c[3]))
    with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as f:
        f.write("group\tscore\tkind\tidentity\tdetail\tplaces\n")
        for c in cand:
            f.write(f"{c[0]}\t{c[1]}\t{c[2]}\t{c[3]}\t{c[4]}\t{' | '.join(c[5][:12])}\n")
    kinds = collections.Counter(o[0] for o in occ)
    groups = collections.Counter(c[0] for c in cand)
    print(f"occurrences={len(occ)} distinct={len(by)} by_kind={dict(kinds)}")
    print(f"registry_ops={len(registry)} actual={actual}")
    print(f"candidates={len(cand)} by_group={dict(groups)}")


if __name__ == "__main__":
    main()
