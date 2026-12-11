#!/usr/bin/env python3
"""X-POL census: policy keys and restated policy values across the FOCUS specification.

Re-runnable with no arguments.  Spec root from $SC_SPEC (default the repository root).
Writes occurrences.tsv and candidates.tsv into $SC_OUT (default the X-POL unit folder).
Prints only counts.
"""
import glob
import json
import os
import re
import sys
from collections import defaultdict

SPEC = os.environ.get("SC_SPEC", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "..", "..")))
OUT = os.environ.get("SC_OUT", os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "units", "X-POL")))
os.makedirs(OUT, exist_ok=True)

AUTH = ["user_requirement", "owner_decision", "manual_specified", "fixture_default", "demo_default", "open_decision"]
BUNDLE_NAMES = {"rebuild-v1": "rebuild-v1.json", "shift-fixture-v1": "shift-fixture-v1.json",
                "shift_fixture": "shift-fixture-v1.json", "grading-demo-v1": "grading-demo-v1.json",
                "gridiron-v1": "gridiron-v1.json"}


def rel(p):
    return os.path.relpath(p, SPEC)


def spec_files():
    pats = ["AGENTS.md", "README.md", "CLAUDE.md", "prompts/*.md", "docs/reference/*.md", "docs/sql/00_SCHEMA_GUIDE.md",
            "schema/**/*.yaml", "schema/*.json", "sql/programmability/*.sql", "sql/tests/**/*.sql", "sql/seed/**/*",
            "fixtures/policies/*.json", "fixtures/economics/*", "tools/*", ".github/**/*"]
    seen = []
    for p in pats:
        for f in sorted(glob.glob(os.path.join(SPEC, p), recursive=True)):
            r = rel(f)
            if r.startswith("focus-app") or r.startswith("sql/ddl") or not os.path.isfile(f):
                continue
            if r.startswith("docs/sql/") and not r.endswith("00_SCHEMA_GUIDE.md"):
                continue
            if f not in seen:
                seen.append(f)
    return seen


# ---------------------------------------------------------------- bundles
bundles = {}
keys = {}  # key -> dict
bundle_line = {}  # (file,key) -> line
for f in sorted(glob.glob(os.path.join(SPEC, "fixtures/policies/*.json"))):
    name = os.path.basename(f)
    d = json.load(open(f))
    bundles[name] = d
    lines = open(f, encoding="utf-8").read().split("\n")
    for k, v in d["values"].items():
        ln = next((i + 1 for i, t in enumerate(lines) if t.strip().startswith('"%s":' % k)), 0)
        keys[k] = {"bundle": name, "value": v.get("value"), "unit": v.get("unit"), "authority": v.get("authority"),
                   "ref": v.get("ref"), "line": ln}
NAMESPACES = sorted({k.split(".")[0] for k in keys})


def norm(v):
    if isinstance(v, str):
        return v
    return json.dumps(v, separators=(", ", ": "), ensure_ascii=False)


def scalar_text(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return v
    return None


occ = []  # identity, kind, attrs, file, line, text
cands = []  # identity, kind, divergence, detail, places


def add_occ(identity, kind, attrs, f, ln, text):
    occ.append((identity, kind, attrs, f, str(ln), text.strip()[:300].replace("\t", " ")))


for k, v in keys.items():
    add_occ(k, "BUNDLE", "value=%s|unit=%s|authority=%s|ref=%s" % (norm(v["value"])[:120], v["unit"], v["authority"], v["ref"]),
            "fixtures/policies/" + v["bundle"], v["line"], k)

# ---------------------------------------------------------------- registry page tables
REG = "docs/reference/03_POLICY_REGISTRY.md"
reg_lines = open(os.path.join(SPEC, REG), encoding="utf-8").read().split("\n")
section = ""
reg_rows = {}
od_table = {}
for i, t in enumerate(reg_lines, 1):
    if t.startswith("#"):
        section = t
    if not t.startswith("| "):
        continue
    cells = [c.strip() for c in re.split(r"(?<!\\)\|", t)[1:-1]]
    if section.startswith("## 3") or section.startswith("### `") or section.startswith("## 4"):
        if len(cells) == 7 and cells[0].startswith("`") and cells[0].strip("`") not in ("Key",):
            k = cells[0].strip("`")
            val = cells[1]
            if val.startswith("`") and val.endswith("`"):
                val = val[1:-1]
            reg_rows[k] = {"line": i, "value": val, "unit": cells[2], "authority": cells[3].strip("`"), "ref": cells[4],
                           "consumer": cells[6], "text": t}
    if section.startswith("## 5") and len(cells) == 5 and re.match(r"(OD|DEC)-\d+", cells[0]):
        od_table[cells[0]] = {"line": i, "keys": re.findall(r"`([a-z_]+(?:\.[a-z0-9_]+)+)`", cells[2]), "choice": cells[3],
                              "effect": cells[4], "topic": cells[1]}

for k, r in reg_rows.items():
    add_occ(k, "REGISTRY_ROW", "value=%s|unit=%s|authority=%s|ref=%s|consumer=%s" % (r["value"][:120], r["unit"], r["authority"],
                                                                                 r["ref"], r["consumer"][:80]), REG, r["line"], r["text"])
    b = keys.get(k)
    if not b:
        cands.append((k, "REGISTRY_KEY_NOT_IN_BUNDLE", 5, "registry row has no bundle key", "%s:%d" % (REG, r["line"])))
        continue
    diffs = []
    bv = norm(b["value"]) if not isinstance(b["value"], str) else json.dumps(b["value"])
    if r["value"].replace("\\|", "|") != bv:
        diffs.append("value reg=%s bundle=%s" % (r["value"][:80], bv[:80]))
    if r["unit"] != b["unit"]:
        diffs.append("unit reg=%s bundle=%s" % (r["unit"], b["unit"]))
    if r["authority"] != b["authority"]:
        diffs.append("authority reg=%s bundle=%s" % (r["authority"], b["authority"]))
    if r["ref"] != b["ref"]:
        diffs.append("ref reg=%s bundle=%s" % (r["ref"], b["ref"]))
    if diffs:
        cands.append((k, "REGISTRY_ROW_VS_BUNDLE", 4 + len(diffs), "; ".join(diffs),
                      "%s:%d ; fixtures/policies/%s:%d" % (REG, r["line"], b["bundle"], b["line"])))
for k, b in keys.items():
    if k not in reg_rows:
        cands.append((k, "BUNDLE_KEY_NOT_ON_REGISTRY", 4, "bundle key has no registry row",
                      "fixtures/policies/%s:%d" % (b["bundle"], b["line"])))

# registry section placement vs bundle
sec_of = {}
section = ""
for i, t in enumerate(reg_lines, 1):
    if t.startswith("#"):
        section = t
    m = re.match(r"\| `([^`]+)` \|", t)
    if m and m.group(1) in reg_rows and reg_rows[m.group(1)]["line"] == i:
        sec_of[m.group(1)] = section
for k, s in sec_of.items():
    b = keys.get(k)
    if not b:
        continue
    exp = {"rebuild-v1.json": "rebuild-v1.json", "shift-fixture-v1.json": "shift-fixture-v1.json",
           "grading-demo-v1.json": "## 4. Grading", "gridiron-v1.json": "## 4a."}[b["bundle"]]
    if exp not in s:
        cands.append((k, "REGISTRY_SECTION_VS_BUNDLE", 5, "row under '%s' but key in %s" % (s, b["bundle"]),
                      "%s:%d" % (REG, reg_rows[k]["line"])))

# ---------------------------------------------------------------- open decisions
bundle_od = defaultdict(list)
for name, d in bundles.items():
    for od in d.get("open_decisions", []):
        bundle_od[od["id"]].append((name, od))
        for k in od.get("keys", []):
            add_occ(od["id"], "BUNDLE_OPEN_DECISION", "key=%s|choice=%s" % (k, norm(od.get("fixture_choice"))[:80]),
                    "fixtures/policies/" + name, 0, od.get("topic", ""))
            if k not in keys:
                cands.append((od["id"], "OD_KEY_NOT_IN_ANY_BUNDLE", 5, "open decision lists key %s" % k, name))
            elif keys[k]["bundle"] != name and not (name == "rebuild-v1.json" and keys[k]["bundle"] == "shift-fixture-v1.json"):
                cands.append((od["id"], "OD_KEY_IN_OTHER_BUNDLE", 4, "%s lists %s, key lives in %s" % (name, k, keys[k]["bundle"]), name))
            else:
                bv = keys[k]["value"]
                if norm(bv) != norm(od.get("fixture_choice")):
                    cands.append((od["id"], "OD_CHOICE_VS_VALUE", 4, "%s fixture_choice=%s value=%s" % (k, norm(od.get("fixture_choice"))[:60], norm(bv)[:60]), name))
    for dd in d.get("decided_decisions", []):
        k = dd.get("policy_key")
        add_occ(dd["id"], "BUNDLE_DECIDED", "key=%s|on=%s" % (k, dd.get("decided_on")), "fixtures/policies/" + name, 0, dd.get("decision", ""))
        if k and k not in keys:
            cands.append((dd["id"], "DECIDED_KEY_NOT_IN_ANY_BUNDLE", 5, "decided decision names key %s" % k, name))
        elif k and keys[k]["authority"] != "owner_decision":
            cands.append((dd["id"], "DECIDED_KEY_AUTHORITY", 3, "%s authority=%s" % (k, keys[k]["authority"]), name))
# keys with authority open_decision: their ref decision must list them
for k, b in keys.items():
    if b["authority"] == "open_decision":
        ids = re.findall(r"(?:OD|DEC)-\d+", b["ref"] or "")
        listed = [i for i in ids if any(k in od.get("keys", []) for _, od in bundle_od.get(i, []))]
        if not listed:
            cands.append((k, "OPEN_DECISION_KEY_NOT_LISTED", 4, "authority open_decision ref=%s not in any open_decisions list" % b["ref"],
                          "fixtures/policies/%s:%d" % (b["bundle"], b["line"])))
    for i_ in re.findall(r"(?:OD|DEC)-\d+", b["ref"] or ""):
        pass
for odid, items in bundle_od.items():
    for name, od in items:
        for k in od.get("keys", []):
            if k in keys and keys[k]["authority"] not in ("open_decision",):
                cands.append((k, "LISTED_OPEN_BUT_AUTHORITY", 2, "%s in %s open_decisions but authority=%s" % (k, odid, keys[k]["authority"]), name))
# registry section 5 vs bundles
for odid, r in od_table.items():
    add_occ(odid, "REGISTRY_OD_ROW", "keys=%s|choice=%s" % (",".join(r["keys"]), r["choice"][:60]), REG, r["line"], r["topic"])
    bk = sorted({k for _, od in bundle_od.get(odid, []) for k in od.get("keys", [])})
    if not bk:
        cands.append((odid, "REGISTRY_OD_NOT_IN_BUNDLES", 5, "section 5 row but no bundle open_decisions entry", "%s:%d" % (REG, r["line"])))
    elif sorted(r["keys"]) != bk:
        cands.append((odid, "REGISTRY_OD_KEYS", 4, "reg=%s bundles=%s" % (r["keys"], bk), "%s:%d" % (REG, r["line"])))
    for _, od in bundle_od.get(odid, []):
        if od.get("live_effect") and od["live_effect"] not in r["effect"] and r["effect"] not in od["live_effect"]:
            cands.append((odid, "REGISTRY_OD_EFFECT_TEXT", 1, "live_effect differs from %s" % _, "%s:%d" % (REG, r["line"])))
for odid in bundle_od:
    if odid not in od_table:
        cands.append((odid, "BUNDLE_OD_NOT_ON_REGISTRY_S5", 4, "bundle open decision missing in section 5", ""))

# ---------------------------------------------------------------- text scan
KEY_RE = re.compile(r"(?<![\w./-])(%s)\.([a-z0-9_]+(?:\.[a-z0-9_]+)*)(?![\w/-]|\.[a-z])" % "|".join(map(re.escape, NAMESPACES)))
EXT = (".py", ".sql", ".md", ".json", ".yaml", ".yml", ".csv", ".txt", ".html", ".js", ".ts", ".sh")
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
VALUE_AFTER = re.compile(r"^`?\s*(?:=|:|is|of|at|to|\()\s*`?\s*(\"?[A-Za-z0-9_.\-:/]+\"?)")
AUTH_RE = re.compile(r"\b(%s)\b" % "|".join(AUTH))
CONSUMER_RE = re.compile(r"(?:focus|queries)/[\w/]+\.(?:py|sql)")
BUNDLE_RE = re.compile(r"\b(rebuild-v1|shift-fixture-v1|grading-demo-v1|gridiron-v1)\b")

mentioned = defaultdict(set)
unknown = defaultdict(list)
value_claims = defaultdict(list)
auth_claims = defaultdict(list)
consumer_claims = defaultdict(list)
bundle_claims = defaultdict(list)
count_claims = []

COUNT_RE = re.compile(r"\b(\d{2,3})\s+(?:policy\s+)?(?:keys|values|constants)\b")

files = spec_files()
for f in files:
    r = rel(f)
    try:
        lines = open(f, encoding="utf-8").read().split("\n")
    except Exception:
        continue
    is_bundle = r.startswith("fixtures/policies/")
    for i, t in enumerate(lines, 1):
        for m in COUNT_RE.finditer(t):
            if is_bundle:
                continue
            count_claims.append((r, i, m.group(0), t))
            add_occ("COUNT:" + m.group(0), "COUNT", "n=%s" % m.group(1), r, i, t)
        found = []
        for m in KEY_RE.finditer(t):
            tok = m.group(0)
            if tok.endswith(EXT) or any(tok.endswith(e) for e in EXT):
                continue
            # trailing sentence period already excluded; strip trailing '.'
            tok = tok.rstrip(".")
            found.append((tok, m.start(), m.end()))
        if not found:
            continue
        keyset = [x for x in found]
        for tok, s, e in keyset:
            if tok in keys:
                k = tok
                sub = ""
            else:
                parts = tok.split(".")
                k = None
                for n in range(len(parts) - 1, 1, -1):
                    if ".".join(parts[:n]) in keys:
                        k = ".".join(parts[:n])
                        sub = ".".join(parts[n:])
                        break
                if k is None:
                    if not is_bundle:
                        unknown[tok].append((r, i, t))
                        add_occ(tok, "UNKNOWN_KEY", "", r, i, t)
                    continue
            if is_bundle and r == "fixtures/policies/" + keys[k]["bundle"] and keys[k]["line"] == i:
                continue
            mentioned[k].add(r)
            attrs = []
            after = t[e:e + 40]
            mv = VALUE_AFTER.match(after)
            if mv and not sub:
                val = mv.group(1).strip('"').rstrip(".,;)")
                attrs.append("value=" + val)
                value_claims[k].append((r, i, val, t))
            single = len({x[0] for x in keyset}) == 1
            am = AUTH_RE.findall(t)
            if single and len(set(am)) == 1 and r != REG:
                attrs.append("authority=" + am[0])
                auth_claims[k].append((r, i, am[0], t))
            cm = CONSUMER_RE.findall(t)
            if single and len(set(cm)) == 1 and r != REG:
                attrs.append("consumer=" + cm[0])
                consumer_claims[k].append((r, i, cm[0], t))
            bm = BUNDLE_RE.findall(t)
            if single and len(set(bm)) == 1 and not is_bundle:
                attrs.append("bundle=" + bm[0])
                bundle_claims[k].append((r, i, bm[0], t))
            add_occ(tok, "MENTION", "|".join(attrs), r, i, t)

# value claims vs bundle
def same_value(claim, bv):
    st = scalar_text(bv)
    if st is None:
        return True  # structured; not compared mechanically
    c = claim.strip("`'\"")
    if c == st:
        return True
    try:
        return float(c) == float(st)
    except ValueError:
        pass
    if c.lower() == st.lower():
        return True
    # value words that are not literals (e.g. "is the", "of the")
    if not re.match(r"^[-\d.]+$|^[A-Z0-9_]+$|^true$|^false$|^null$", c):
        return True
    return False


for k, cl in value_claims.items():
    for r, i, val, t in cl:
        if not same_value(val, keys[k]["value"]):
            cands.append((k, "TEXT_VALUE_VS_BUNDLE", 6, "text=%s bundle=%s" % (val, scalar_text(keys[k]["value"])), "%s:%d" % (r, i)))
for k, cl in auth_claims.items():
    for r, i, a, t in cl:
        if a != keys[k]["authority"]:
            cands.append((k, "TEXT_AUTHORITY_VS_BUNDLE", 5, "text=%s bundle=%s" % (a, keys[k]["authority"]), "%s:%d" % (r, i)))
for k, cl in consumer_claims.items():
    regc = reg_rows.get(k, {}).get("consumer", "")
    for r, i, c, t in cl:
        if regc and c not in regc:
            cands.append((k, "TEXT_CONSUMER_VS_REGISTRY", 4, "text=%s registry=%s" % (c, regc[:80]), "%s:%d" % (r, i)))
for k, cl in bundle_claims.items():
    exp = keys[k]["bundle"].replace(".json", "")
    for r, i, bname, t in cl:
        if bname != exp and not (exp == "shift-fixture-v1" and bname == "rebuild-v1"):
            cands.append((k, "TEXT_BUNDLE_VS_BUNDLE", 3, "text=%s bundle=%s" % (bname, exp), "%s:%d" % (r, i)))
for tok, cl in unknown.items():
    places = " ; ".join("%s:%d" % (r, i) for r, i, _ in cl[:6])
    cands.append((tok, "KEY_NOT_IN_ANY_BUNDLE", 5 if len(cl) > 1 else 4, "%d mentions" % len(cl), places))
for k in keys:
    others = {f for f in mentioned[k] if f not in (REG,) and not f.startswith("fixtures/policies/")}
    if not others:
        cands.append((k, "BUNDLE_KEY_ONLY_IN_BUNDLE_AND_REGISTRY", 1, "no prompt/page/sql mentions", ""))

# ---------------------------------------------------------------- counts
actual = {name: len(d["values"]) for name, d in bundles.items()}
total = sum(actual.values())
fixture_demo = sum(1 for v in keys.values() if v["authority"] in ("fixture_default", "demo_default"))
by_auth = defaultdict(int)
for v in keys.values():
    by_auth[v["authority"]] += 1
crosswalk_rows = 0
section = ""
cw_files = defaultdict(int)
new_list = []
for i, t in enumerate(reg_lines, 1):
    if t.startswith("#"):
        section = t
    if section.startswith("## 8") and t.startswith("| `"):
        crosswalk_rows += 1
        cells = [c.strip() for c in t.split("|")[1:-1]]
        cw_files[cells[1]] += 1
    if t.startswith("**New in the rebuild"):
        new_list = re.findall(r"`([^`]+)`", t)
        m = re.search(r"\((\d+) keys\)", t)
        if m and int(m.group(1)) != len(new_list):
            cands.append(("COUNT:new-in-rebuild", "STATED_COUNT", 6, "stated %s listed %d" % (m.group(1), len(new_list)), "%s:%d" % (REG, i)))
        notkey = [x for x in new_list if x not in keys]
        if notkey:
            cands.append(("COUNT:new-in-rebuild", "NEW_LIST_NOT_IN_BUNDLES", 4, ",".join(notkey), "%s:%d" % (REG, i)))
        dups = sorted({x for x in new_list if new_list.count(x) > 1})
        if dups:
            cands.append(("COUNT:new-in-rebuild", "NEW_LIST_DUPLICATES", 3, ",".join(dups), "%s:%d" % (REG, i)))
# keys neither in crosswalk targets nor in new list
cw_text = "\n".join(t for t in reg_lines if t.startswith("| `"))
for k in keys:
    if k not in new_list:
        # appears in a crosswalk row as rebuild target?
        if not re.search(r"## 8", "") and not any(("`%s`" % k) in t for t in reg_lines[[i for i, x in enumerate(reg_lines) if x.startswith("## 8")][0]:]):
            cands.append((k, "KEY_NOT_IN_CROSSWALK_OR_NEW_LIST", 2, "", REG))
summary_counts = {"actual_per_bundle": actual, "total": total, "fixture_or_demo": fixture_demo,
                  "by_authority": dict(by_auth), "crosswalk_rows": crosswalk_rows, "crosswalk_by_file": dict(cw_files),
                  "new_list": len(new_list), "registry_rows": len(reg_rows)}
for r, i, s, t in count_claims:
    add_occ("COUNT", "COUNT_CLAIM", s, r, i, t)
with open(os.path.join(OUT, "counts.json"), "w") as fh:
    json.dump(summary_counts, fh, indent=1)


# ---------------------------------------------------------------- module tables: consumer claims with several keys
for f in files:
    r = rel(f)
    if not r.startswith(("prompts/", "docs/reference/")) or r == REG:
        continue
    for i, t in enumerate(open(f, encoding="utf-8").read().split("\n"), 1):
        m = re.match(r"\|\s*`((?:focus|queries)/[\w/]+\.(?:py|sql))`", t)
        if not m:
            continue
        mod = m.group(1)
        for km in KEY_RE.finditer(t):
            k = km.group(0).rstrip(".")
            if k in keys and reg_rows.get(k) and mod not in reg_rows[k]["consumer"]:
                add_occ(k, "MODULE_ROW", "consumer=" + mod, r, i, t)
                cands.append((k, "MODULE_ROW_VS_REGISTRY_CONSUMER", 3, "row module=%s registry=%s" % (mod, reg_rows[k]["consumer"][:70]), "%s:%d" % (r, i)))

# ---------------------------------------------------------------- engine constants named as policy keys
sec = ""
for i, t in enumerate(reg_lines, 1):
    if t.startswith("#"):
        sec = t
    if "Engine constants" in sec and t.startswith("| `"):
        const = t.split("|")[1].strip().strip("`")
        base = re.sub(r"\[.*", "", const).lower()
        for k in keys:
            if k.split(".")[-1] == base or k.split(".")[-1].startswith(base.replace("cod_decay", "cod_decay")):
                cands.append((k, "ENGINE_CONSTANT_IS_POLICY_KEY", 6, "engine constant %s also bundle key %s" % (const, k),
                              "%s:%d ; fixtures/policies/%s:%d" % (REG, i, keys[k]["bundle"], keys[k]["line"])))

# ---------------------------------------------------------------- stated counts vs actual
for r, i, s_, t in count_claims:
    n = int(s_.split()[0])
    if "fixture_default" in t and "demo_default" in t and n != fixture_demo:
        cands.append(("COUNT:fixture_or_demo", "STATED_COUNT", 6, "stated %d actual %d" % (n, fixture_demo), "%s:%d" % (r, i)))
    for bname, cnt in actual.items():
        b = bname.replace(".json", "")
        if b in t and re.search(r"\b%d\b" % cnt, t) is None and "keys" in s_ and n not in actual.values() and n != total and n not in (164, 126, 121, 15, 28):
            cands.append(("COUNT:" + b, "STATED_COUNT", 5, "stated %d actual %d" % (n, cnt), "%s:%d" % (r, i)))

# ---------------------------------------------------------------- prose restatements of policy numbers (concept patterns)
CONCEPTS = [
    ("activation.fraction_numerator", 85, r"(\d+)\s*%[^|.]{0,30}activ|activation cap[^|.]{0,40}?(\d+)\s*%|floor\((\d+)\s*[·*x×]\s*N"),
    ("travel.changed_aircraft_minutes", 15, r"(\d+)[- ]min(?:ute)?s?\s+(?:of\s+)?(?:travel|transfer)|(?:travel|transfer)\s+(?:of|=|is)\s+(\d+)\s*min"),
    ("shift.maximum_ot_minutes", 60, r"(\d+)\s+(?:authorized\s+)?(?:overtime|OT)\s+min|(?:overtime|OT)\s+(?:cap|of|=|is|limit)\s+(\d+)\s*min"),
    ("qa.total_ip_minutes", 45, r"(\d+)\s*(?:minutes?|min)\s+(?:of\s+)?(?:total\s+)?(?:in-process|IP)\b|\bIP\s+(?:total\s+)?(?:=|is)\s*(\d+)"),
    ("qa.final_minutes", 45, r"(\d+)\s*(?:minutes?|min)\s+(?:of\s+)?final|final inspection\s+(?:of|=|is)\s+(\d+)"),
    ("commitment.horizon_calendar_days", 3, r"(\d+)[- ]day commitment|commitment horizon\s+(?:of|=|is)\s+(\d+)|defend(?:s|ed)?\s+(?:the\s+)?(?:first|next)\s+(\d+)\s+days"),
    ("forecast.hysteresis_days", 2, r"hysteresis\s+(?:of|=|is|band of)?\s*[<]?\s*(\d+)\s*(?:calendar\s+)?days?"),
    ("forecast.bad_news_days", 7, r"(?:>=|≥|at least)\s*(\d+)\s*days?\s+(?:worse|later)|bad[- ]news[^|.]{0,20}?(\d+)\s*days?"),
    ("pipeline.pre_shift_budget_minutes", 20, r"(\d+)[- ]minute\s+(?:pre-shift\s+)?(?:window|budget)|within\s+(\d+)\s+minutes\s+of\s+the\s+(?:data\s+)?cut"),
    ("performance.evidence_retention_days", 90, r"evidence[^|.]{0,30}?(?:kept|retained|for)\s+(\d+)\s+days|(\d+)[- ]day\s+(?:per-unit\s+)?evidence"),
    ("due.grace_days", 2, r"744[^|.]{0,40}?(?:\+|plus)\s*(\d+)\s*(?:calendar\s+)?days?"),
    ("duration.max_segment_minutes", 240, r"segments?\s+(?:of\s+)?(?:at most|<=|≤|up to|max(?:imum)?)\s*(\d+)\s*min|(\d+)[- ]minute segments?"),
    ("optimizer.seed", 2601027, r"seed\s*(?:=|:|is|of)?\s*`?(\d{5,})"),
    ("score.bands", 90, r"\bA\s*(?:>=|≥)\s*(\d+)|bands?\s+(\d+)\s*/\s*\d+\s*/\s*\d+"),
    ("score.attainment_weight", 80, r"(\d+)\s*%\s*(?:of the same planned|credit|attainment)|attainment weight\s+(?:of\s+)?(?:0\.)?(\d+)"),
    ("score.oos_rate", 10, r"(\d+)\s*%\s+of the affected|out-of-sequence charge[^|.]{0,20}?(\d+)\s*%"),
    ("api.page_max", 500, r"(?:max(?:imum)?\s+page(?:\s+size)?|page_size\s*<=?)\s*(?:of\s+|is\s+|=\s*)?(\d+)"),
    ("api.page_default", 100, r"default\s+page(?:\s+size)?\s*(?:of\s+|is\s+|=\s*)?(\d+)"),
    ("pipeline.cut_lead_before_shift_minutes", 20, r"(\d+)\s+minutes\s+before\s+(?:the\s+)?(?:target\s+)?shift\s+start"),
    ("pipeline.late_risk_alert_minutes_before_shift", 5, r"late[_ ]risk[^|]{0,60}?(\d+)\s+minutes|(\d+)\s+minutes before the shift starts?[^|]{0,40}late"),
    ("support.virtual_people_per_team_shift", 10, r"(\d+)\s+(?:synthetic|virtual)\s+people"),
    ("crew.rare_holders_max", 2, r"held by (?:at most|<=|≤)\s*(\d+)"),
    ("duration.minimum_fixture_sample", 30, r"(?:at least|>=|≥|minimum(?: of)?)\s*(\d+)\s+(?:admitted\s+)?(?:completed\s+)?episodes"),
    ("duration.stale_after_days", 365, r"older than\s+(\d+)\s+days[^|]{0,30}(?:cohort|duration|episode)|(?:cohort|duration|episode)s?[^|]{0,30}older than\s+(\d+)\s+days"),
    ("dispatch.max_source_age_hours", 24, r"(?:dispatch)[^|.]{0,60}?(\d+)\s*h(?:ours)?\b"),
    ("admission.max_capture_skew_minutes", 30, r"(?:capture(?:d)?\s+(?:skew|within))[^|.]{0,20}?(\d+)\s*min"),
    ("shift.no_start_buffer_minutes", 30, r"regular(?: minutes)?\s*(?:−|-|minus)\s*(\d+)\b"),
    ("disruption.notes_min_chars", 10, r"(?:at least|>=|≥|minimum(?: of)?)\s*(\d+)\s+char"),
    ("gate.weight", 35, r"gate\s+weight[^|.]{0,15}?(\d+)|(\d+)\s*%\s+(?:gate|of the gate)"),
    ("gate.cap_days", 5, r"gate[^|.]{0,40}?cap(?:ped)?\s+(?:at\s+)?(\d+)\s+days"),
    ("xp.level_size", 1000, r"(\d[\d,]*)\s+XP\s+per\s+level|level\s+(?:size|every)\s+(?:of\s+)?(\d[\d,]*)\s*XP"),
    ("performance.team_target_score", 80, r"team target(?: score)?\s+(?:of\s+|is\s+|=\s*)?(\d+)"),
    ("gridiron.ratings.initial", 70, r"(?:initial|start(?:ing)?)\s+rating\s+(?:of\s+|is\s+|=\s*)?(\d+(?:\.\d+)?)|ratings? start (?:at|from)\s+(\d+(?:\.\d+)?)"),
    ("gridiron.ratings.weekly_cap", 5, r"(?:weekly|per[- ]week)\s+(?:rating\s+)?(?:cap|change|move)[^|.]{0,20}?(\d+(?:\.\d+)?)\s*(?:rating\s+)?points?"),
    ("gridiron.season.regular_weeks", 10, r"(\d+)[- ]week (?:regular )?season|regular season of\s+(\d+)\s+weeks"),
    ("gridiron.season.playoff_franchises", 4, r"(?:top|best)\s+(\d+)\s+franchises|(\d+)[- ](?:franchise|team)\s+playoff"),
    ("gridiron.week.evidence_lag_hours", 48, r"(\d+)\s*h(?:ours)?\s+(?:evidence\s+)?lag|evidence lag[^|.]{0,15}?(\d+)\s*h"),
    ("gridiron.revision.lookback_days", 28, r"look(?:s)?\s*back\s+(\d+)\s+days|lookback[^|.]{0,15}?(\d+)\s+days"),
    ("gridiron.sim.max_plays", 400, r"(\d+)\s+plays|max(?:imum)?\s+plays[^|.]{0,10}?(\d+)"),
    ("gridiron.lineup.min_ready_players", 11, r"(\d+)\s+ready players|at least\s+(\d+)\s+players"),
    ("optimizer.max_neighborhood_moves", 400, r"(\d+)\s+(?:neighbou?rhood\s+)?moves"),
    ("optimizer.max_repairs", 20, r"(\d+)\s+(?:delay[- ])?repair(?: passes| boosts)?\b"),
    ("crew.search_bound_combinations", 2000, r"(\d[\d,]*)\s+(?:crew\s+)?combinations"),
    ("crew.match_max_nodes", 20000, r"(\d[\d,]*)\s+(?:search\s+)?nodes"),
    ("retention.minimum_keep_days", 30, r"shorter than\s+(\d+)\s+days|(?:minimum|at least)\s+(\d+)\s+days[^|]{0,30}(?:retention|purge|keep)"),
    ("planning.repair_max_incumbent_age_hours", 12, r"incumbent[^|.]{0,40}?older than\s+(\d+)\s*h"),
    ("pipeline.step_max_attempts", 3, r"after\s+(\d+)\s+attempts"),
    ("api.command_budget_max_seconds", 1800, r"budget_seconds[^|.]{0,30}?(?:>|above|over|<=|≤|max(?:imum)?)\s*(\d+)"),
    ("explanations.timeout_seconds", 10, r"(?:provider|explanation)[^|.]{0,30}?timeout[^|.]{0,10}?(\d+)\s*s"),
]
for f in files:
    r = rel(f)
    if r.startswith("fixtures/policies/") or r == REG and False:
        continue
    lines = open(f, encoding="utf-8", errors="replace").read().split("\n")
    for i, t in enumerate(lines, 1):
        for k, exp, pat in CONCEPTS:
            for m in re.finditer(pat, t, re.I):
                g = next((x for x in m.groups() if x), None)
                if g is None:
                    continue
                try:
                    v = float(g.replace(",", ""))
                except ValueError:
                    continue
                add_occ(k, "PROSE_NUMBER", "value=%s" % g, r, i, t)
                if v != float(exp):
                    cands.append((k, "PROSE_NUMBER_VS_BUNDLE", 3, "prose=%s bundle=%s (%s)" % (g, exp, m.group(0)[:60]), "%s:%d" % (r, i)))


# ---------------------------------------------------------------- tables elsewhere whose first cell is a policy key
def lit_eq(cell, bv):
    c = cell.strip().strip("`").strip()
    c = c.replace("\\|", "|")
    if c == norm(bv) or (isinstance(bv, str) and c.strip('"') == bv):
        return True
    st = scalar_text(bv)
    if st is not None:
        try:
            return float(c.replace(",", "").split()[0]) == float(st)
        except (ValueError, IndexError):
            return c.strip('"').lower() == st.lower()
    # structured: compare loosely by the numbers / words it contains
    nums_c = re.findall(r"-?\d+(?:\.\d+)?", c)
    nums_b = re.findall(r"-?\d+(?:\.\d+)?", norm(bv))
    words_c = set(re.findall(r"[A-Z][A-Z0-9_]{2,}", c))
    words_b = set(re.findall(r"[A-Z][A-Z0-9_]{2,}", norm(bv)))
    if words_c and words_b:
        return words_c <= words_b and [n for n in nums_c] == [n for n in nums_b][:len(nums_c)] if nums_c else words_c <= words_b
    return nums_c == nums_b[:len(nums_c)] if nums_c else True
for f in files:
    r = rel(f)
    if r == REG or not r.endswith(".md"):
        continue
    for i, t in enumerate(open(f, encoding="utf-8").read().split("\n"), 1):
        m = re.match(r"\|\s*`([a-z_]+(?:\.[a-z0-9_]+)+)`\s*\|([^|]*(?:\\\|[^|]*)*)\|(.*)", t)
        if not m or m.group(1) not in keys:
            continue
        k = m.group(1)
        cell = m.group(2).strip()
        add_occ(k, "TABLE_ROW", "value=" + cell[:100], r, i, t)
        if cell and not re.match(r"^(rebuild|grading|gridiron|shift)", cell) and not lit_eq(cell, keys[k]["value"]):
            cands.append((k, "TABLE_VALUE_VS_BUNDLE", 5, "table=%s bundle=%s" % (cell[:70], norm(keys[k]["value"])[:70]), "%s:%d" % (r, i)))
        am = set(AUTH_RE.findall(t))
        if len(am) == 1 and keys[k]["authority"] not in am:
            cands.append((k, "TABLE_AUTHORITY_VS_BUNDLE", 5, "table=%s bundle=%s" % (list(am)[0], keys[k]["authority"]), "%s:%d" % (r, i)))


# ---------------------------------------------------------------- multi-key table rows: authority labels
for f in files:
    r = rel(f)
    if r == REG or not r.endswith(".md"):
        continue
    for i, t in enumerate(open(f, encoding="utf-8").read().split("\n"), 1):
        if not t.startswith("|"):
            continue
        cells = [c.strip() for c in t.split("|")[1:-1]]
        if len(cells) < 2:
            continue
        ks = [x for x in re.findall(r"`([a-z_]+(?:\.[a-z0-9_]+)+)`", cells[0]) if x in keys]
        if len(ks) < 2:
            continue
        labels = set(AUTH_RE.findall(" ".join(cells[1:])))
        if not labels:
            continue
        for k in ks:
            if keys[k]["authority"] not in labels:
                cands.append((k, "MULTIROW_AUTHORITY_VS_BUNDLE", 5, "row labels=%s bundle=%s" % ("/".join(sorted(labels)), keys[k]["authority"]), "%s:%d" % (r, i)))
                add_occ(k, "TABLE_ROW_MULTI", "authority=" + "/".join(sorted(labels)), r, i, t)

# ---------------------------------------------------------------- write
with open(os.path.join(OUT, "occurrences.tsv"), "w", encoding="utf-8") as fh:
    fh.write("identity\tkind\tattrs\tfile\tline\ttext\n")
    for o in occ:
        fh.write("\t".join(o) + "\n")
groups = defaultdict(list)
for c in cands:
    groups[c[0]].append(c)
order = sorted(groups, key=lambda g: (-max(x[2] for x in groups[g]), -len(groups[g]), g))
with open(os.path.join(OUT, "candidates.tsv"), "w", encoding="utf-8") as fh:
    fh.write("group\tidentity\tkind\tdivergence\tdetail\tplaces\n")
    for n, g in enumerate(order, 1):
        for c in sorted(groups[g], key=lambda x: -x[2]):
            fh.write("%d\t%s\t%s\t%d\t%s\t%s\n" % (n, c[0], c[1], c[2], c[3].replace("\t", " "), c[4]))
print("files=%d occurrences=%d distinct=%d candidates=%d groups=%d bundle_keys=%d registry_rows=%d" % (
    len(files), len(occ), len({o[0] for o in occ}), len(cands), len(groups), len(keys), len(reg_rows)))
print("counts: " + json.dumps(summary_counts["actual_per_bundle"]) + " total=%d fixture_or_demo=%d crosswalk_rows=%d new_list=%d" % (
    total, fixture_demo, crosswalk_rows, len(new_list)))
