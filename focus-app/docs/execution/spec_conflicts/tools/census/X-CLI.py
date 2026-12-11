#!/usr/bin/env python3
"""Census X-CLI: every CLI command, subcommand, flag, process role, exit code and tool named in the specification.

Re-runnable with no arguments. Spec root from $SC_SPEC (default the repository root).
Writes occurrences.tsv and candidates.tsv into the unit working directory ($SC_OUT or the default below).
Prints only counts.
"""
import collections
import os
import re
import sys

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-CLI")))

SCAN = ["AGENTS.md", "CLAUDE.md", "README.md", "prompts", "docs/reference", "docs/sql/00_SCHEMA_GUIDE.md",
        "schema", "sql/programmability", "sql/tests", "sql/seed", "fixtures/policies", "fixtures/economics",
        "tools", ".github"]
EXCLUDE_PARTS = ("focus-app", "sql/ddl")
CATALOG_FILE = "docs/reference/10_PIPELINE_AND_OPERATIONS.md"
ARCH_FILE = "docs/reference/02_ARCHITECTURE.md"


def files():
    for entry in SCAN:
        p = os.path.join(SPEC, entry)
        if os.path.isfile(p):
            yield entry
        elif os.path.isdir(p):
            for root, dirs, fs in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in ("__pycache__",))
                for f in sorted(fs):
                    rel = os.path.relpath(os.path.join(root, f), SPEC)
                    if any(x in rel for x in EXCLUDE_PARTS):
                        continue
                    if rel.startswith("docs/sql/") and not rel.endswith("00_SCHEMA_GUIDE.md"):
                        continue
                    if f.endswith((".md", ".yaml", ".yml", ".json", ".sql", ".py", ".sh", ".csv", ".txt")):
                        yield rel


FLAG = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")
INVOKE = re.compile(r"(?:python3?\s+-m\s+)?focus\.cli\s+([a-z][a-z0-9-]*)((?:\s+[^\s`]+)*)")
TOOL = re.compile(r"(?:python3?\s+|bash\s+)?(tools/[A-Za-z_]+\.(?:py|sh))((?:[ \t]+[^\s`|;)]+)*)")
ROLELIST = re.compile(r"--role\s+((?:[a-z<>]+\|)+[a-z<>]+)")
EXIT = re.compile(r"\bexit(?:\s+code)?s?\s*[*=]*\s*\**([0-3])\**|\b([0-3]);\s*([0-3])\s+[a-z]")


def backtick_spans(line):
    return [(m.start(1), m.end(1)) for m in re.finditer(r"`([^`]+)`", line)]


def segment(line, pos):
    """Text of the invocation starting at pos: up to the closing backtick if inside one, else up to a comment."""
    for a, b in backtick_spans(line):
        if a <= pos < b:
            return line[pos:b]
    seg = line[pos:]
    seg = re.split(r"\s#\s|\s\|\s(?=[^`]*$)|`", seg)[0]
    return seg


def main():
    occ = []  # (kind, identity, attr, value, file, line, text)

    def add(kind, ident, attr, value, f, n, text):
        occ.append((kind, ident, attr, value, f, n, text.strip()[:300]))

    all_text = {}
    for f in files():
        try:
            with open(os.path.join(SPEC, f), encoding="utf-8") as fh:
                lines = fh.read().split("\n")
        except (UnicodeDecodeError, OSError):
            continue
        all_text[f] = lines
        in_catalog = False
        in_proc = False
        for i, line in enumerate(lines, 1):
            # ---- catalog rows (10 §6) ----
            if f == CATALOG_FILE:
                if line.startswith("## "):
                    in_catalog = line.startswith("## 6.")
                if in_catalog and line.startswith("| `"):
                    cells = [c.strip() for c in re.split(r"(?<!\\)\|(?![^`]*`[^`]*$)", line.strip().strip("|"))]
                    cmds = re.findall(r"`([a-z][a-z0-9-]*)`", cells[0])
                    # cells split crudely: rejoin by locating role/output from the right
                    parts = line.strip().strip("|").split(" | ")
                    role = parts[-2].strip() if len(parts) >= 4 else ""
                    args = " | ".join(parts[1:-2]) if len(parts) >= 4 else ""
                    for c in cmds:
                        add("catalog", c, "role", role, f, i, line)
                        for fl in sorted(set(FLAG.findall(args))):
                            add("catalog_flag", c, "flag", fl, f, i, line)
                        sub = re.match(r"`?([a-z][a-z-]*(?:\|[a-z][a-z-]*)+|build|load)\b", args.strip("` "))
                        if sub and not args.strip().startswith("`--"):
                            for s in sub.group(1).split("|"):
                                add("catalog_sub", c, "subcommand", s, f, i, line)
            # ---- process table (02 §2) ----
            if f == ARCH_FILE:
                if line.startswith("## "):
                    in_proc = line.startswith("## 2.")
                m = re.match(r"\| `([a-z]+)` \| ", line)
                if in_proc and m:
                    add("process", "FOCUS_ROLE", "value", m.group(1), f, i, line)
            # ---- FOCUS_ROLE value list in the registry ----
            if "`FOCUS_ROLE`" in line and "\\|" in line:
                for v in re.findall(r"\b([a-z]+)\s*\\\|", line) + re.findall(r"\\\|\s*([a-z]+)", line):
                    add("focus_role_setting", "FOCUS_ROLE", "value", v, f, i, line)
            # ---- invocations ----
            for m in INVOKE.finditer(line):
                cmd = m.group(1)
                seg = segment(line, m.start())
                rest = seg[seg.find(cmd) + len(cmd):]
                toks = rest.split()
                sub = toks[0] if toks and re.fullmatch(r"[a-z][a-z-]*(\\?\|[a-z][a-z-]*)*", toks[0]) else ""
                add("invoke", cmd, "subcommand", sub.replace("\\", ""), f, i, line)
                for fl in sorted(set(FLAG.findall(rest))):
                    add("invoke_flag", cmd, "flag", fl, f, i, line)
            # bare backticked invocations of catalog commands, e.g. `pipeline --key ci --role all`
            for a, b in backtick_spans(line):
                span = line[a:b]
                mm = re.match(r"([a-z][a-z0-9-]*)(\s+[a-z][a-z-]*)?\s+--", span)
                if mm and "focus.cli" not in span and not span.startswith(("python", "pytest", "cf ", "rsconnect", "bash")):
                    add("bare", mm.group(1), "subcommand", (mm.group(2) or "").strip(), f, i, line)
                    for fl in sorted(set(FLAG.findall(span))):
                        add("bare_flag", mm.group(1), "flag", fl, f, i, line)
            # ---- role lists ----
            for m in ROLELIST.finditer(line):
                pre = line[:m.start()]
                cm = re.findall(r"(?:focus\.cli\s+|`)([a-z][a-z-]*)\s*$", pre.split("|")[-1] + " ") or \
                    re.findall(r"`([a-z][a-z-]*)`", pre)
                owner = cm[-1] if cm else "?"
                add("rolelist", owner, "roles", m.group(1), f, i, line)
            if "FOCUS_ROLE=" in line:
                for v in re.findall(r"FOCUS_ROLE=\$?([a-z]+)", line):
                    add("focus_role_env", "FOCUS_ROLE", "value", v, f, i, line)
            # ---- tools ----
            for m in TOOL.finditer(line):
                tool = m.group(1)
                args = segment(line, m.start())
                add("tool", tool, "args", " ".join(args.split()[1:] if args.startswith(("python", "bash")) else args.split()[1:])[:120], f, i, line)
                if re.match(r"\|\s*`" + re.escape(tool), line.strip()) or re.match(r"\s*" + re.escape(tool) + r"\s+#", line):
                    add("tool_built", tool, "deliverable", "row", f, i, line)
            # ---- exit codes on lines that name a command ----
            if ("focus.cli" in line or "tools/" in line) and re.search(r"\bexit", line):
                for m in re.finditer(r"\bexit(?:\s+code)?s?\W{0,4}([0-3])", line):
                    add("exit", "line", "code", m.group(1), f, i, line)

    # ---- tool existence and argparse ----
    tool_args = {}
    for t in ("schema_tool.py", "economics_seed.py"):
        p = os.path.join(SPEC, "tools", t)
        if os.path.exists(p):
            src = open(p, encoding="utf-8").read()
            subs = set(re.findall(r"add_parser\(\"([a-z-]+)\"", src))
            flags = set(re.findall(r"add_argument\(\"(--[a-z-]+)\"", src))
            tool_args["tools/" + t] = (subs, flags)

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as fh:
        fh.write("kind\tidentity\tattribute\tvalue\tfile\tline\ttext\n")
        for o in occ:
            fh.write("\t".join(str(x).replace("\t", " ") for x in o) + "\n")

    # ---- candidates ----
    cands = []  # (group, score, kind, detail, places)
    by = collections.defaultdict(list)
    for o in occ:
        by[(o[0], o[1])].append(o)
    catalog_cmds = {o[1] for o in occ if o[0] == "catalog"}
    used_cmds = collections.defaultdict(list)
    for o in occ:
        if o[0] in ("invoke", "bare"):
            used_cmds[o[1]].append(o)
    known = catalog_cmds | {c for c in used_cmds if any(x[0] == "invoke" for x in used_cmds[c])}

    def places(lst, k=6):
        return "; ".join(f"{x[4]}:{x[5]}" for x in lst[:k]) + (f" (+{len(lst) - k})" if len(lst) > k else "")

    # 1. used but absent from catalog
    for c, lst in sorted(used_cmds.items()):
        if c not in catalog_cmds and any(x[0] == "invoke" for x in lst):
            cands.append((f"cmd:{c}", len(lst), "USED_NOT_IN_CATALOG", c, places(lst)))
    # 2. catalog command never invoked outside the catalog
    for c in sorted(catalog_cmds):
        outside = [x for x in used_cmds.get(c, []) if x[4] != CATALOG_FILE or x[0] == "invoke"]
        if not outside:
            cands.append((f"cmd:{c}", 1, "CATALOG_NOT_USED", c, places(by[("catalog", c)])))
    # 3. flags used but not in catalog row
    cat_flags = collections.defaultdict(set)
    for o in occ:
        if o[0] == "catalog_flag":
            cat_flags[o[1]].add(o[3])
    for o in occ:
        pass
    flag_use = collections.defaultdict(list)
    for o in occ:
        if o[0] in ("invoke_flag", "bare_flag") and o[1] in catalog_cmds and o[1] in known:
            if o[3] not in cat_flags[o[1]]:
                flag_use[(o[1], o[3])].append(o)
    for (c, fl), lst in sorted(flag_use.items()):
        cands.append((f"cmd:{c}", len(lst), "FLAG_NOT_IN_CATALOG", f"{c} {fl}", places(lst)))
    # 4. subcommand disagreement
    cat_sub = collections.defaultdict(set)
    for o in occ:
        if o[0] == "catalog_sub":
            cat_sub[o[1]].add(o[3])
    sub_use = collections.defaultdict(list)
    for o in occ:
        if o[0] in ("invoke", "bare") and o[3]:
            for s in o[3].split("|"):
                if cat_sub.get(o[1]) is not None and s not in cat_sub[o[1]]:
                    sub_use[(o[1], s)].append(o)
                elif o[1] in catalog_cmds and not cat_sub.get(o[1]):
                    sub_use[(o[1], s)].append(o)
    for (c, s), lst in sorted(sub_use.items()):
        cands.append((f"cmd:{c}", len(lst) + 2, "SUBCOMMAND_NOT_IN_CATALOG", f"{c} {s}", places(lst)))
    # 5. role lists
    rl = collections.defaultdict(set)
    for o in occ:
        if o[0] == "rolelist":
            rl[o[1]].add((o[3], f"{o[4]}:{o[5]}"))
    for owner, vals in sorted(rl.items()):
        distinct = {v for v, _ in vals}
        if len(distinct) > 1:
            cands.append((f"roles:{owner}", 10 * len(distinct), "ROLE_LIST_DIFFERS", " vs ".join(sorted(distinct)),
                          "; ".join(sorted(p for _, p in vals))))
    proc = {o[3] for o in occ if o[0] == "process"}
    setting = {o[3] for o in occ if o[0] == "focus_role_setting"}
    prefl = set()
    for o in occ:
        if o[0] == "rolelist" and o[1] == "preflight" and o[4] == CATALOG_FILE:
            prefl |= set(o[3].split("|"))
    for name, s in (("02 process table", proc), ("FOCUS_ROLE setting", setting), ("10 preflight --role", prefl)):
        for name2, s2 in (("02 process table", proc), ("FOCUS_ROLE setting", setting), ("10 preflight --role", prefl)):
            if name < name2 and s and s2 and s != s2:
                cands.append(("roles:FOCUS_ROLE", 20, "ROLE_SET_DIFFERS",
                              f"{name} only {sorted(s - s2)}; {name2} only {sorted(s2 - s)}", ""))
    env_roles = {o[3] for o in occ if o[0] == "focus_role_env"}
    for r in sorted(env_roles - setting - {"r"}):
        cands.append(("roles:FOCUS_ROLE", 5, "ENV_ROLE_NOT_IN_SETTING", r, ""))
    # 6. tools
    built = {o[1] for o in occ if o[0] == "tool_built"}
    tools_seen = collections.defaultdict(list)
    for o in occ:
        if o[0] == "tool":
            tools_seen[o[1]].append(o)
    for t, lst in sorted(tools_seen.items()):
        exists = os.path.exists(os.path.join(SPEC, t))
        if not exists and t not in built:
            cands.append((f"tool:{t}", len(lst) + 5, "TOOL_NEITHER_EXISTS_NOR_BUILT", t, places(lst)))
        if t in tool_args:
            subs, flags = tool_args[t]
            for o in lst:
                toks = o[3].split()
                for tok in toks:
                    if tok.startswith("--") and re.fullmatch(r"--[a-z-]+", tok) and tok not in flags:
                        cands.append((f"tool:{t}", 8, "TOOL_FLAG_UNDEFINED", f"{t} {tok}", f"{o[4]}:{o[5]}"))
                if subs and toks and re.fullmatch(r"[a-z-]+", toks[0]) and toks[0] not in subs:
                    cands.append((f"tool:{t}", 8, "TOOL_SUBCOMMAND_UNDEFINED", f"{t} {toks[0]}", f"{o[4]}:{o[5]}"))
    catalog_tools = set()
    for o in occ:
        if o[0] == "tool" and o[4] == CATALOG_FILE:
            catalog_tools.add(o[1])
    for t in sorted(built - catalog_tools):
        cands.append((f"tool:{t}", 3, "TOOL_BUILT_NOT_IN_CATALOG", t, places([o for o in occ if o[0] == "tool_built" and o[1] == t])))

    agg = collections.defaultdict(int)
    for c in cands:
        agg[c[0]] += c[1]
    cands.sort(key=lambda c: (-agg[c[0]], c[0], -c[1]))
    with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as fh:
        fh.write("group\tweight\tkind\tdetail\tplaces\n")
        for c in cands:
            fh.write("\t".join(str(x) for x in c) + "\n")
    distinct = {(o[0].split("_")[0], o[1]) for o in occ}
    print(f"files={len(all_text)} occurrences={len(occ)} distinct_identities={len(distinct)} "
          f"catalog_commands={len(catalog_cmds)} used_commands={len(used_cmds)} "
          f"candidates={len(cands)} candidate_groups={len(agg)}")


if __name__ == "__main__":
    sys.exit(main())
