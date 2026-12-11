#!/usr/bin/env python3
"""Merge the per-unit ledgers into one register of differences, select what the final reader judges, render the report.

  consolidate.py merge                     -> out/register.json, printed counts
  consolidate.py select [--per N] [--units A,B] [--tiers 1,2]  -> out/adj/batch_KK.json + packet_KK.txt (groups for the final reader;
                                              tier 1 owner decisions and reader disagreements, 2 plan / score / money,
                                              3 access / stored history, 4 random samples of the rest and of the refuted)
  consolidate.py adjudicate FILE           -> append final rulings (JSON array / object / lines) to out/adjudications.jsonl
  consolidate.py adj-status                -> which selected groups still lack a final ruling
  consolidate.py same-as [--apply]         -> pairs the final reader called the same difference, not yet folded together
                                              (--apply folds them: one line per pair in out/merges.jsonl)
  consolidate.py merge-add ID ID [..] why=TEXT -> fold reports of one difference together (kept in out/merges.jsonl)
  consolidate.py reliability               -> how often the final ruling upheld the second reader (overall and on samples)
  consolidate.py render DEST               -> DEST/SPEC_CONFLICTS.md and DEST/spec_conflicts/*

Standard library only. Reads the ledger written by sc.py (same folder layout).
"""
import hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sc  # noqa: E402  (the ledger tool: paths, quote checks, context blocks)

ROOT = sc.ROOT
OUT = os.path.join(ROOT, 'out')
MAT = ('PLAN', 'SCORE', 'MONEY', 'ACCESS', 'HISTORY')
RANK = {'CONFIRMED': 0, 'PARTLY': 1, 'UNJUDGED': 2, 'REFUTED': 3}
RULINGS = ('STANDS', 'PARTLY', 'DOES_NOT_STAND')
OWNER_KINDS = ('BUSINESS', 'SPECIFICATION')


def h(s):
    return int(hashlib.sha1(s.encode('utf-8')).hexdigest()[:8], 16)


def spans_of(side):
    if not isinstance(side, dict) or not side.get('file'):
        return None
    if not (side.get('quote') or '').strip():
        return (side['file'], None)
    try:
        return (side['file'], sc.parse_lines(side.get('lines', '')))
    except ValueError:
        return (side['file'], None)


def ov(s, t, tol=1):
    """Do two cited sides point at the same place?"""
    if not s or not t or s[0] != t[0]:
        return False
    if s[1] is None or t[1] is None:
        return s[1] is None and t[1] is None
    for a, b in s[1]:
        for c, d in t[1]:
            if (b - a) > 25 or (d - c) > 25:
                if (a, b) == (c, d):
                    return True
                continue
            if a - tol <= d and c - tol <= b:
                return True
    return False


def load_units():
    units, recs = {}, []
    if not os.path.isdir(sc.UNITS):
        return units, recs
    defs = {}
    try:
        defs = json.load(open(os.path.join(ROOT, 'units.json'), encoding='utf-8'))
    except Exception:
        pass
    for u in sorted(os.listdir(sc.UNITS)):
        d = os.path.join(sc.UNITS, u)
        if not os.path.isdir(d):
            continue
        have = sc.jl_read(os.path.join(d, 'findings.jsonl'))
        vs = sc.latest_verdicts(d)
        meta = {'unit': u, 'findings': len(have), 'judged': 0, 'confirmed': 0, 'partly': 0, 'refuted': 0, 'unjudged': 0,
                'swept': False, 'complete': None, 'coverage': '', 'not_covered': '', 'notes': '', 'verify_parts': 0,
                'kind': (defs.get(u) or {}).get('kind') or ('prompt' if re.fullmatch(r'P\d\d', u) else ''),
                'title': (defs.get(u) or {}).get('title', ''), 'files': (defs.get(u) or {}).get('files', [])}
        dn = os.path.join(d, 'DONE.json')
        if os.path.exists(dn):
            try:
                dj = json.load(open(dn, encoding='utf-8'))
                meta['swept'] = True
                meta['complete'] = bool(dj.get('complete', True))
                for k in ('coverage', 'not_covered', 'notes'):
                    v = dj.get(k, '')
                    meta[k] = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            except Exception:
                meta['swept'] = True
        meta['verify_parts'] = len([f for f in os.listdir(d) if f.startswith('VERIFIED')])
        for f in have:
            r = dict(f)
            v = vs.get(f['id'])
            r['unit'] = u
            r['status'] = v['verdict'] if v else 'UNJUDGED'
            r['first'] = {k: f.get(k) for k in ('class', 'matter', 'recommend', 'basis', 'correction') if f.get(k) is not None}
            r['reason'] = (v or {}).get('reason', '')
            r['needs_owner'] = False
            r['owner_question'] = f.get('owner_question', '') or ''
            r['impact'] = ''
            r['settled_by'] = ''
            if v and v['verdict'] != 'REFUTED':
                for k in ('class', 'matter', 'recommend', 'basis', 'correction'):
                    if v.get(k):
                        r[k] = v[k]
                r['needs_owner'] = bool(v.get('needs_owner'))
                r['owner_question'] = v.get('owner_question', '') or r['owner_question']
                r['impact'] = v.get('impact', '') or ''
                r['settled_by'] = v.get('settled_by', '') or ''
            r.setdefault('matter', 'NONE')
            r.setdefault('recommend', 'NEITHER')
            r.setdefault('kind', 'CONTRADICTION')
            meta['judged'] += 1 if v else 0
            meta[{'CONFIRMED': 'confirmed', 'PARTLY': 'partly', 'REFUTED': 'refuted', 'UNJUDGED': 'unjudged'}[r['status']]] += 1
            recs.append(r)
        units[u] = meta
    return units, recs


def winner_place(r):
    """Where the recommended reading stands (file), so that A/B flips between two reports of one difference compare."""
    rec = r.get('recommend')
    if rec == 'A':
        return r['a'].get('file')
    if rec == 'B':
        return r['b'].get('file')
    return rec


def build_groups(recs):
    n = len(recs)
    sp = [(spans_of(r.get('a')), spans_of(r.get('b'))) for r in recs]
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    byfile = {}
    for i, (a, b) in enumerate(sp):
        for s in (a, b):
            if s:
                byfile.setdefault(s[0], set()).add(i)
    cand = set()
    for f, idx in byfile.items():
        idx = sorted(idx)
        for x in range(len(idx)):
            for y in range(x + 1, len(idx)):
                cand.add((idx[x], idx[y]))
    related = {i: set() for i in range(n)}
    # out/splits.jsonl: reports a final judge found to be a different difference from the reports whose passages they
    # share; such a report is never folded by overlap of passages, only by an explicit line of out/merges.jsonl
    split = {x.get('id') for x in sc.jl_read(os.path.join(OUT, 'splits.jsonl'))}
    for i, j in cand:
        (a, b), (c, d) = sp[i], sp[j]
        same = (ov(a, c) and ov(b, d)) or (ov(a, d) and ov(b, c))
        if same and (recs[i]['id'] in split or recs[j]['id'] in split):
            related[i].add(j)
            related[j].add(i)
        elif same:
            parent[find(i)] = find(j)
        elif ov(a, c) or ov(a, d) or ov(b, c) or ov(b, d):
            related[i].add(j)
            related[j].add(i)
    idx_of = {r['id']: i for i, r in enumerate(recs)}
    # a split recorded with "hard" also undoes the folds of out/merges.jsonl that were recorded before it (a checker
    # found that the report is a different difference); a fold recorded after the split holds
    hard = {}
    for x in sc.jl_read(os.path.join(OUT, 'splits.jsonl')):
        if x.get('hard'):
            hard[x.get('id')] = max(hard.get(x.get('id'), 0), int(x.get('merges_before', 0)))
    for k, m in enumerate(sc.jl_read(os.path.join(OUT, 'merges.jsonl'))):
        ids = [idx_of[x] for x in m.get('ids', []) if x in idx_of and not (x in hard and k < hard[x])]
        for x in ids[1:]:
            parent[find(x)] = find(ids[0])
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    out = []
    gid_of = {}
    for root, members in groups.items():
        ms = sorted(members, key=lambda i: (RANK[recs[i]['status']], recs[i].get('class') != 'BEHAVIOR',
                                            not recs[i].get('needs_owner'), recs[i]['id']))
        p = recs[ms[0]]
        live = [recs[i] for i in ms if recs[i]['status'] != 'REFUTED']
        g = {'id': p['id'], 'members': [recs[i]['id'] for i in ms], 'units': sorted({recs[i]['unit'] for i in ms}),
             'status': p['status'], 'flags': []}
        if live:
            g['class'] = 'BEHAVIOR' if any(r.get('class') == 'BEHAVIOR' for r in live) else 'EDITORIAL'
            g['matter'] = next((r['matter'] for r in live if r.get('class') == 'BEHAVIOR' and r.get('matter') in MAT),
                               next((r['matter'] for r in live if r.get('matter') in MAT), p.get('matter', 'NONE')))
            g['owner_ruled'] = next((r['settled_by'] for r in live if str(r.get('settled_by', '')).lower().startswith('owner ruling')), '')
            g['needs_owner'] = any(r.get('needs_owner') for r in live) and not g['owner_ruled']
            if len({r.get('class') for r in live}) > 1:
                g['flags'].append('class_disagree')
            if len({winner_place(r) for r in live}) > 1:
                g['flags'].append('recommend_disagree')
            if len(live) < len(ms):
                g['flags'].append('verdicts_disagree')
        else:
            g['class'] = p.get('class')
            g['matter'] = p.get('matter', 'NONE')
            g['needs_owner'] = False
        if any(recs[i]['status'] == 'UNJUDGED' for i in ms) and g['status'] == 'UNJUDGED':
            g['flags'].append('unjudged')
        for i in ms:
            gid_of[i] = g['id']
        g['_m'] = ms
        out.append(g)
    for g in out:
        rel = set()
        for i in g['_m']:
            for j in related[i]:
                if gid_of[j] != g['id']:
                    rel.add(gid_of[j])
        g['related'] = sorted(rel)[:12]
        del g['_m']
    out.sort(key=lambda g: g['id'])
    return out


def cmd_merge(quiet=False):
    units, recs = load_units()
    groups = build_groups(recs)
    os.makedirs(OUT, exist_ok=True)
    reg = {'units': units, 'records': {r['id']: r for r in recs}, 'groups': groups}
    global RECS_FOR_WHY, THIRD
    RECS_FOR_WHY = reg['records']
    THIRD = third_readings()
    # written to a temporary file and moved into place: other readers load the register while it is rebuilt
    tmp = os.path.join(OUT, 'register.json.tmp.%d' % os.getpid())
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(reg, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(OUT, 'register.json'))
    if not quiet:
        live = [g for g in groups if g['status'] != 'REFUTED']
        print('units %d | findings %d | groups %d (not refuted %d, refuted %d)' % (
            len(units), len(recs), len(groups), len(live), len(groups) - len(live)))
        c = {}
        for g in live:
            k = (g['status'], g['class'], g['matter'])
            c[k] = c.get(k, 0) + 1
        for k in sorted(c):
            print('   %-10s %-9s %-9s %4d' % (k + (c[k],)))
        print('needs owner: %d | verdicts disagree: %d | recommend disagree: %d | class disagree: %d | unjudged groups: %d' % (
            sum(1 for g in live if g['needs_owner']), sum(1 for g in groups if 'verdicts_disagree' in g['flags']),
            sum(1 for g in live if 'recommend_disagree' in g['flags']), sum(1 for g in live if 'class_disagree' in g['flags']),
            sum(1 for g in groups if g['status'] == 'UNJUDGED')))
        print('multi-member groups: %d (findings folded: %d)' % (sum(1 for g in groups if len(g['members']) > 1),
                                                                 sum(len(g['members']) - 1 for g in groups)))
    return reg


def why_selected(g):
    why = []
    global THIRD
    if THIRD is None:
        THIRD = third_readings()
    if THIRD and RECS_FOR_WHY is not None:
        d = third_disagrees(g, RECS_FOR_WHY, THIRD)
        if d:
            why.append('third reader disagrees: ' + d)
    if g['status'] == 'REFUTED':
        if h(g['id']) % 5 == 0:
            why.append('sample of refuted findings')
        return why
    if g.get('needs_owner'):
        why.append('second reader says the owner must decide')
    if 'verdicts_disagree' in g['flags']:
        why.append('two second readers disagree (one refuted, one confirmed)')
    if 'recommend_disagree' in g['flags']:
        why.append('two reports recommend different readings')
    if g['class'] == 'BEHAVIOR' and g['matter'] in MAT:
        why.append('behavior-changing: ' + g['matter'])
    if not why and h(g['id']) % 20 == 0:
        why.append('sample of the remaining findings')
    return why


RECS_FOR_WHY = None   # set by cmd_merge (the records by id), so that why_selected can compare a third reading


def tier_of(g):
    """Order in which groups get a final ruling: 1 owner decisions and reader disagreements; 2 behavior that changes a plan,
    a score or a dollar figure; 3 behavior that changes access or stored history; 4 the random samples; 0 not selected."""
    if not why_selected(g):
        return 0
    if any(x.startswith('third reader disagrees') for x in why_selected(g)):
        return 1
    if g['status'] == 'REFUTED':
        return 4
    if g.get('needs_owner') or ('verdicts_disagree' in g['flags']) or ('recommend_disagree' in g['flags']):
        return 1
    if g['class'] == 'BEHAVIOR' and g['matter'] in ('PLAN', 'SCORE', 'MONEY'):
        return 2
    if g['class'] == 'BEHAVIOR' and g['matter'] in MAT:
        return 3
    return 4


def load_reg():
    p = os.path.join(OUT, 'register.json')
    reg = json.load(open(p, encoding='utf-8'))
    global RECS_FOR_WHY, THIRD
    RECS_FOR_WHY = reg['records']
    THIRD = third_readings()
    return reg


def adjudications():
    out = {}
    for i, v in enumerate(sc.jl_read(os.path.join(OUT, 'adjudications.jsonl'))):
        v['_seq'] = i          # position in the append-only store: a later line replaces an earlier one of the same id
        out[v['id']] = v
    return out


def third_readings():
    """Third readings (out/third_readings.jsonl): rulings in the final judge's format, given by a reader of the second
    pool on groups that were not selected for the final judgment. The last line per id is the one in force."""
    out = {}
    for i, v in enumerate(sc.jl_read(os.path.join(OUT, 'third_readings.jsonl'))):
        v['_seq'] = i
        out[v['id']] = v
    return out


def third_of(g, thr):
    """(report id, third reading) of a group, or (None, None)."""
    for m in g['members']:
        if m in thr:
            return m, thr[m]
    return None, None


def thirds_of(g, thr):
    """Every (report id, third reading) of a group, in member order."""
    return [(m, thr[m]) for m in g['members'] if m in thr]


def third_disagrees(g, recs, thr):
    """Why a third reader's ruling on a group differs from the second reader's view ('' when none does).
    Such a group goes to the final judge. Every third reading of a folded group is compared (reports folded after
    they were read a third time each carry their own)."""
    refuted = g['status'] == 'REFUTED'
    for m, t in thirds_of(g, thr):
        r = recs[m]
        if refuted or r.get('status') == 'REFUTED':
            # a report its second reader refuted (inside a group that otherwise stands, or a refuted group)
            if t['ruling'] != 'DOES_NOT_STAND':
                return 'the second reader refuted it, the third reader says it stands'
            continue
        if t['ruling'] == 'DOES_NOT_STAND':
            return 'the second reader confirmed it, the third reader says it does not stand'
        if t.get('needs_owner'):
            return 'the third reader says the owner must decide'
        if t.get('class') == 'BEHAVIOR' and t.get('matter') in MAT:
            return 'the third reader says it changes %s' % t['matter']
        if r.get('status') != 'REFUTED' and winner_place(dict(r, recommend=t.get('recommend'))) != winner_place(r):
            return 'the third reader recommends another reading than the second reader'
        if t.get('class') != g.get('class'):
            return 'the third reader classes it %s, the second reader %s' % (t.get('class'), g.get('class'))
    return ''


THIRD = None      # cache of third readings for why_selected

def _norm_ruling(v):
    d = {k: v[k] for k in v if k != 'id' and not k.startswith('_')}
    for k in ('same_as', 'reconciles'):
        if isinstance(d.get(k), str):
            d[k] = [x for x in re.split(r'[\s,;]+', d[k]) if x]
    return json.dumps(d, sort_keys=True, ensure_ascii=False)


_SEEN = None


def seen_map(refresh=False):
    """What each ruling in force was written in sight of. {('final' | 'third', report id): {'packet': name,
    'reports': [report ids shown in the packet group], 'thirds': [report ids whose third reading was shown]}}.
    Found by matching the stored ruling with the rulings in the readers' work folders and reading that packet."""
    global _SEEN
    if _SEEN is not None and not refresh:
        return _SEEN
    import glob
    d = os.path.join(OUT, 'adj')
    out = {}
    if not glob.glob(os.path.join(d, '*packet_*.txt')):
        # no packets here (a copy of the ledger without the judges' work folders): use the saved map
        p = os.path.join(OUT, 'seen.json')
        if os.path.exists(p):
            for k, v in json.load(open(p, encoding='utf-8')).items():
                out[tuple(k.split(':', 1))] = v
        _SEEN = out
        return out
    for kind, store, wpat, ppre in (('final', adjudications(), 'work_', 'packet_'), ('third', third_readings(), 'twork_', 'tpacket_'),
                                    ('final', adjudications(), 'rwork_', 'rpacket_'),
                                    ('third', third_readings(), 'rtwork_', 'rpacket_')):
        written = {}
        for wd in sorted(glob.glob(os.path.join(d, wpat + '*'))):
            n = os.path.basename(wd)[len(wpat):]
            for f in sorted(glob.glob(os.path.join(wd, '*.json'))):
                try:
                    items = sc.load_items(f)
                except Exception:
                    continue
                for it in items:
                    if isinstance(it, dict) and it.get('id') and it.get('ruling'):
                        written[(it['id'], _norm_ruling(it))] = n
        packets = {}
        for rid, v in store.items():
            n = written.get((rid, _norm_ruling(v)))
            if n is None:
                continue
            if n not in packets:
                blocks = {}
                pp = os.path.join(d, '%s%s.txt' % (ppre, n))
                if os.path.exists(pp):
                    cur = None
                    for line in open(pp, encoding='utf-8'):
                        m = re.match(r'GROUP (\S+)   class=', line)
                        if m:
                            cur = {'reports': [], 'thirds': []}
                            blocks[m.group(1)] = cur
                            continue
                        if cur is None:
                            continue
                        m = re.match(r'REPORT (\S+)   second reader:', line)
                        if m:
                            cur['reports'].append(m.group(1))
                            continue
                        m = re.match(r'A THIRD READER .* RULED ON REPORT (\S+) - its', line)
                        if m:
                            cur['thirds'].append(m.group(1))
                packets[n] = blocks
            blk = packets[n].get(rid) or next((b for b in packets[n].values() if rid in b['reports']), None)
            if blk and (kind, rid) not in out:
                out[(kind, rid)] = {'packet': ppre + n, 'reports': list(blk['reports']), 'thirds': list(blk['thirds'])}
    _SEEN = out
    return out


def cmd_seen():
    """Write out/seen.json: for every ruling in force, the packet it was written from and the reports and third readings
    that packet showed (so that the comparison of rulings can be repeated without the judges' work folders)."""
    sm = seen_map(refresh=True)
    with open(os.path.join(OUT, 'seen.json'), 'w', encoding='utf-8') as f:
        json.dump({'%s:%s' % k: v for k, v in sorted(sm.items())}, f, ensure_ascii=False, indent=0, sort_keys=True)
    print('%d ruling(s) mapped to the packet they were written from -> out/seen.json' % len(sm))
    return 0


def group_rulings(g, adj, thr):
    """Every ruling in force inside a group: [(report id, ruling, 'final' | 'third')], finals first. A third reading of a
    report that also has a final ruling is superseded by it (the final judge saw it)."""
    out = [(m, adj[m], 'final') for m in g['members'] if m in adj]
    out += [(m, thr[m], 'third') for m in g['members'] if m in thr and m not in adj]
    return out


def unseen_by(g, m0, kind0, adj, thr):
    """What the ruling (m0, kind0) of a group was written WITHOUT sight of: (reports, rulings) - member reports that were
    not in its packet, and other rulings in force in the group that its packet did not show."""
    sm = seen_map().get((kind0, m0)) or {'reports': [m0], 'thirds': []}
    reports = [m for m in g['members'] if m not in sm['reports']]
    rulings = []
    for m, r, k in group_rulings(g, adj, thr):
        if m == m0 and k == kind0:
            continue
        if k == 'third' and m in sm['thirds']:
            continue
        rulings.append((m, k))
    return reports, rulings




def packet_text(g, recs, why, ctx=8, done=None):
    L = []
    L.append('=' * 112)
    L.append('GROUP %s   class=%s matter=%s   reported %d time(s) by unit(s) %s' % (g['id'], g['class'], g['matter'], len(g['members']),
                                                                                  ','.join(g['units'])))
    L.append('WHY YOU JUDGE IT: ' + '; '.join(why))
    for rid in g.get('related') or []:
        r = recs.get(rid)
        if r and r.get('status') != 'REFUTED':
            a = (done or {}).get(rid)
            L.append('RELATED GROUP %s (cites one of the same passages%s): %s' % (
                rid, '; already ruled: ' + a['ruling'] + (', owner question' if a.get('needs_owner') else '') if a else '', r['title'][:260]))
    for mid in g['members']:
        r = recs[mid]
        L.append('-' * 112)
        L.append('REPORT %s   second reader: %s   kind=%s   class=%s matter=%s%s' % (
            r['id'], r['status'], r.get('kind'), r.get('class'), r.get('matter'), '   NEEDS OWNER' if r.get('needs_owner') else ''))
        L.append('TITLE: ' + r['title'])
        for nm in ('a', 'b'):
            s = r[nm]
            L.append('SIDE %s: %s lines %s' % (nm.upper(), s['file'], s.get('lines')))
            if (s.get('quote') or '').strip():
                L.append('   quoted: ' + s['quote'].strip()[:900])
            L.extend(sc.ctx_block(s, ctx))
        for s in r.get('others') or []:
            L.append('OTHER (%s): %s lines %s' % (s.get('agrees', s.get('agrees_with', '?')), s['file'], s.get('lines')))
            if (s.get('quote') or '').strip():
                L.append('   quoted: ' + s['quote'].strip()[:500])
        for k, lab in (('depends', 'WHAT DEPENDS ON IT (first reader)'), ('recomputed', 'RECOMPUTED'), ('safer', 'SAFER READING'),
                       ('reason', 'SECOND READER, REASON'), ('recommend', 'RECOMMENDED SIDE'), ('basis', 'BASIS'),
                       ('settled_by', 'SETTLED BY'), ('impact', 'IMPACT IF THE WRONG SIDE IS BUILT'),
                       ('correction', 'PROPOSED CORRECTION'), ('owner_question', 'QUESTION FOR THE OWNER')):
            if r.get(k):
                L.append('%s: %s' % (lab, str(r[k]).strip()))
        fr = r.get('first') or {}
        if fr.get('recommend') and fr.get('recommend') != r.get('recommend'):
            L.append('FIRST READER RECOMMENDED: %s  (%s)' % (fr.get('recommend'), str(fr.get('basis', ''))[:400]))
    for tm, t in thirds_of(g, THIRD or {}):
        L.append('-' * 112)
        L.append('A THIRD READER (same instructions as yours, a less capable reader) RULED ON REPORT %s - its "A" and "B" are the sides of that report:' % tm)
        for k in RULING_KEYS:
            if t.get(k) not in (None, '', []) and k != 'id':
                L.append('   %s: %s' % (k, t[k] if not isinstance(t[k], (list, dict)) else json.dumps(t[k], ensure_ascii=False)))
    return '\n'.join(L)


def cmd_select_third(per=10, editorial=False):
    """Groups that are NOT selected for the final judgment, have no final ruling and no third reading: behavior at the
    interface level and refuted findings (with editorial=True the editorial ones too) -> third-reading packets
    out/adj/tbatch_NNN.json + tpacket_NNN.txt (same packet format as the final judgment)."""
    reg = cmd_merge(quiet=True)
    recs = reg['records']
    done = adjudications()
    thr = third_readings()
    d = os.path.join(OUT, 'adj')
    os.makedirs(d, exist_ok=True)
    inflight = set()
    for f in os.listdir(d):
        if re.fullmatch(r't?batch_\d+\.json', f):
            inflight.update(x['id'] for x in json.load(open(os.path.join(d, f), encoding='utf-8')))
    sel = []
    for g in reg['groups']:
        if why_selected(g) or any(m in done or m in thr for m in g['members']) or (set(g['members']) & inflight):
            continue
        if any(recs[m]['status'] == 'UNJUDGED' for m in g['members']):
            continue
        if g['status'] == 'REFUTED':
            sel.append((g, ['third reading: a finding the second reader refuted']))
        elif g.get('class') == 'BEHAVIOR':
            sel.append((g, ['third reading: behavior at the level of names, paths, codes and counts']))
        elif editorial:
            sel.append((g, ['third reading: editorial']))
    sel.sort(key=lambda x: (recs[x[0]['id']]['a']['file'], recs[x[0]['id']]['b']['file'], x[0]['id']))
    nb = max([int(m.group(1)) for m in (re.fullmatch(r'tbatch_(\d+)\.json', f) for f in os.listdir(d)) if m] or [0])
    first = nb + 1
    for k in range(0, len(sel), per):
        nb += 1
        chunk = sel[k:k + per]
        with open(os.path.join(d, 'tbatch_%03d.json' % nb), 'w', encoding='utf-8') as f:
            json.dump([{'id': g['id'], 'why': why} for g, why in chunk], f, ensure_ascii=False, indent=1)
        with open(os.path.join(d, 'tpacket_%03d.txt' % nb), 'w', encoding='utf-8') as f:
            f.write('# Third-reading packet %03d: %d group(s)\n\n' % (nb, len(chunk)))
            f.write('\n\n'.join(packet_text(g, recs, why, done=done) for g, why in chunk) + '\n')
    c = {}
    for g, why in sel:
        c[why[0]] = c.get(why[0], 0) + 1
    print('new third-reading batches: %s' % (' '.join('%03d' % k for k in range(first, nb + 1)) or 'none'))
    print('selected %d group(s) in %d batch(es) of up to %d' % (len(sel), nb - first + 1, per))
    for w in sorted(c):
        print('   %-80s %4d' % (w, c[w]))
    return 0


def cmd_select(per=12, only=None, tiers=None):
    reg = cmd_merge(quiet=True)
    recs = reg['records']
    done = adjudications()
    sel = []
    waiting = 0
    for g in reg['groups']:
        why = why_selected(g)
        if not why or any(m in done for m in g['members']):
            continue
        if any(recs[m]['status'] == 'UNJUDGED' for m in g['members']) or (only and not (set(g['units']) & only)) \
                or (tiers and tier_of(g) not in tiers):
            waiting += 1
            continue
        sel.append((g, why))
    # keep groups that touch the same files together so that the final reader reads a file once
    sel.sort(key=lambda x: (recs[x[0]['id']]['a']['file'], recs[x[0]['id']]['b']['file'], x[0]['id']))
    d = os.path.join(OUT, 'adj')
    os.makedirs(d, exist_ok=True)
    nb = max([int(m.group(1)) for m in (re.fullmatch(r'batch_(\d+)\.json', f) for f in os.listdir(d)) if m] or [0])
    first = nb + 1
    inflight = set()
    for f in os.listdir(d):
        if re.fullmatch(r'batch_\d+\.json', f):
            inflight.update(x['id'] for x in json.load(open(os.path.join(d, f), encoding='utf-8')))
    sel = [(g, why) for g, why in sel if not (set(g['members']) & inflight)]
    for k in range(0, len(sel), per):
        nb += 1
        chunk = sel[k:k + per]
        with open(os.path.join(d, 'batch_%03d.json' % nb), 'w', encoding='utf-8') as f:
            json.dump([{'id': g['id'], 'why': why} for g, why in chunk], f, ensure_ascii=False, indent=1)
        with open(os.path.join(d, 'packet_%03d.txt' % nb), 'w', encoding='utf-8') as f:
            f.write('# Final-judgment packet %03d: %d group(s)\n\n' % (nb, len(chunk)))
            f.write('\n\n'.join(packet_text(g, recs, why, done=done) for g, why in chunk) + '\n')
    c = {}
    for g, why in sel:
        for w in why:
            w = w.split(':')[0]
            c[w] = c.get(w, 0) + 1
    print('new batches: %s' % (' '.join('%03d' % k for k in range(first, nb + 1)) or 'none'))
    print('selected %d group(s) in %d batch(es) of up to %d; already ruled: %d; waiting (second reading not finished, or unit / tier not asked for): %d' % (len(sel), nb - first + 1, per, len(done), waiting))
    for w in sorted(c):
        print('   %-60s %4d' % (w, c[w]))
    return 0


def cmd_adjudicate(path, third=False):
    reg = load_reg()
    gids = {g['id'] for g in reg['groups']}
    member_to_gid = {m: g['id'] for g in reg['groups'] for m in g['members']}
    ok = bad = 0
    for i, v in enumerate(sc.load_items(path), 1):
        errs = []
        if not isinstance(v, dict):
            errs.append('not an object')
        else:
            # A ruling is stored under the id of the report it was written on (its "A" and "B" are the sides of THAT
            # report). The id is never moved onto the group's first report: two reports of one difference often label
            # the sides the other way round, so moving the id would flip the recommended side.
            if v.get('id') not in member_to_gid:
                errs.append('unknown report id %r' % v.get('id'))
            if v.get('ruling') not in RULINGS:
                errs.append('ruling must be one of %s' % (RULINGS,))
            if not str(v.get('reason', '')).strip():
                errs.append('reason missing')
            if v.get('ruling') in ('STANDS', 'PARTLY'):
                if v.get('class') not in sc.CLASSES:
                    errs.append('class must be one of %s' % (sc.CLASSES,))
                if v.get('matter') not in sc.MATTERS:
                    errs.append('matter must be one of %s' % (sc.MATTERS,))
                if v.get('recommend') not in sc.RECS:
                    errs.append('recommend must be one of %s' % (sc.RECS,))
                for k in ('plain', 'basis', 'correction'):
                    if not str(v.get(k, '')).strip():
                        errs.append('%s missing' % k)
                if not isinstance(v.get('needs_owner'), bool):
                    errs.append('needs_owner must be true or false')
                elif v['needs_owner']:
                    for k in ('owner_question', 'default_in_force'):
                        if not str(v.get(k, '')).strip():
                            errs.append('%s missing (required when needs_owner)' % k)
                    if v.get('owner_kind') not in OWNER_KINDS:
                        errs.append('owner_kind must be one of %s (required when needs_owner)' % (OWNER_KINDS,))
            if v.get('reconciles'):
                if isinstance(v['reconciles'], str):
                    v['reconciles'] = [x for x in re.split(r'[\s,;]+', v['reconciles']) if x]
                unknown = [x for x in v['reconciles'] if x not in member_to_gid]
                if unknown:
                    errs.append('reconciles names unknown id(s) %s' % unknown)
            if v.get('same_as'):
                if isinstance(v['same_as'], str):
                    v['same_as'] = [x for x in re.split(r'[\s,;]+', v['same_as']) if x]
                unknown = [x for x in v['same_as'] if x not in member_to_gid]
                if unknown:
                    errs.append('same_as names unknown id(s) %s' % unknown)
        if errs:
            bad += 1
            print('REJECTED ruling #%d (%s): %s' % (i, v.get('id') if isinstance(v, dict) else '?', '; '.join(errs)))
            continue
        sc.jl_append(os.path.join(OUT, 'third_readings.jsonl' if third else 'adjudications.jsonl'), v)
        ok += 1
    if third:
        print('third readings stored %d, rejected %d; groups with a third reading: %d' % (ok, bad, len(third_readings())))
    else:
        print('rulings stored %d, rejected %d; groups with a final ruling: %d' % (ok, bad, len(adjudications())))
    return 0 if not bad else 1


RULING_KEYS = ('id', 'ruling', 'title', 'class', 'matter', 'recommend', 'needs_owner', 'owner_kind', 'owner_question',
               'default_in_force', 'basis', 'reason', 'plain', 'impact', 'correction', 'same_as', 'reconciles')


def ruling_text(member, a, kind='final'):
    L = ['%s GIVEN ON REPORT %s (its "A" and "B" are the sides of REPORT %s):' % (
        'FINAL RULING' if kind == 'final' else 'THIRD READING (a less capable reader than a final judge)', member, member)]
    for k in RULING_KEYS:
        if a.get(k) not in (None, '', []):
            L.append('   %s: %s' % (k, a[k] if not isinstance(a[k], (list, dict)) else json.dumps(a[k], ensure_ascii=False)))
    return '\n'.join(L)


def _write_rpackets(clusters, per, kind):
    """clusters: list of (list of groups, why text). Writes out/adj/rbatch_NNN.json and rpacket_NNN.txt: each case is ONE
    folded difference with every report in full (as in a final-judgment packet) and every ruling in force inside it."""
    reg = load_reg()
    recs = reg['records']
    done = adjudications()
    thr = third_readings()
    seen = seen_map(refresh=True)
    d = os.path.join(OUT, 'adj')
    os.makedirs(d, exist_ok=True)
    nb = max([int(m.group(1)) for m in (re.fullmatch(r'rbatch_(\d+)\.json', f) for f in os.listdir(d)) if m] or [0])
    first = nb + 1
    for k in range(0, len(clusters), per):
        nb += 1
        chunk = clusters[k:k + per]
        with open(os.path.join(d, 'rbatch_%03d.json' % nb), 'w', encoding='utf-8') as f:
            json.dump([{'ids': [g['id'] for g in gs], 'why': why, 'kind': kind} for gs, why in chunk], f, ensure_ascii=False, indent=1)
        with open(os.path.join(d, 'rpacket_%03d.txt' % nb), 'w', encoding='utf-8') as f:
            f.write('# Reconciliation packet %03d: %d case(s)\n' % (nb, len(chunk)))
            for n, (gs, why) in enumerate(chunk, 1):
                f.write('\n\n' + '#' * 112 + '\nCASE %d of %d   (%s)\nWHY IT IS HERE: %s\nGROUPS IN THIS CASE: %s\n' % (
                    n, len(chunk), kind, why, ', '.join(g['id'] for g in gs)))
                for g in gs:
                    f.write('\n' + packet_text(g, recs, ['reconciliation'], done=done) + '\n')
                    R = group_rulings(g, done, thr)
                    for m, r, kd in R:
                        if kd != 'final':
                            continue          # the third readings are printed by packet_text above
                        sm = seen.get((kd, m)) or {}
                        f.write('-' * 112 + '\n' + ruling_text(m, r, kd) + '\n   (written in sight of the reports: %s)\n' % ', '.join(sm.get('reports') or [m]))
                    if not R:
                        f.write('-' * 112 + '\n(no ruling on this group yet: the second reader\'s view above is the one in force)\n')
                    f.write('-' * 112 + '\nWRITE ONE RULING FOR THIS DIFFERENCE with "id": "%s" - its "A" and "B" are the sides of REPORT %s - and "reconciles": %s\n' % (
                        g['id'], g['id'], json.dumps([m for m in g['members'] if m != g['id']])))
    print('new reconciliation batches: %s' % (' '.join('%03d' % k for k in range(first, nb + 1)) or 'none'))
    return 0


def cmd_reconcile_select(per_group=4, per_cross=3, dry=False, recut=False):
    """out/consistency/to_reconcile.json (written by consist.py collect) -> reconciliation packets. Cases inside one folded
    difference ("in_group") and cases across differences are cut into separate packets. A case that already went into a
    packet (same ids) is not cut again; an in-group case whose group has a reconciling ruling by now is skipped.
    With --recut a family across differences is cut even if the same differences went into a packet in an earlier round
    (a later round of the cross-difference check found them to disagree again)."""
    import render  # noqa: E402
    reg = cmd_merge(quiet=True)
    recs = reg['records']
    adj = adjudications()
    thr = third_readings()
    gid = {m: g['id'] for g in reg['groups'] for m in g['members']}
    G = {g['id']: g for g in reg['groups']}
    p = os.path.join(OUT, 'consistency', 'to_reconcile.json')
    cases = json.load(open(p, encoding='utf-8')) if os.path.exists(p) else []
    d = os.path.join(OUT, 'adj')
    os.makedirs(d, exist_ok=True)
    cut = set()
    for f in os.listdir(d):
        if re.fullmatch(r'rbatch_\d+\.json', f):
            for x in json.load(open(os.path.join(d, f), encoding='utf-8')):
                cut.add((x.get('kind', '')[:3], tuple(sorted(x.get('ids', [])))))
    def level(gs):
        """A case goes to a final judge when any of its differences carries a final ruling, waits for the owner or
        changes a plan, a score, a dollar figure, access or stored history; otherwise a third reader reconciles it."""
        for g in gs:
            e = render.effective(g, recs, adj, thr)
            if any(m in adj for m in g['members']) or e.get('needs_owner') or (e.get('class') == 'BEHAVIOR' and e.get('matter') in MAT):
                return 'final'
        return 'third'
    def level_x(gs):
        """A family of cases across differences. A final judge settles it when a difference of the family waits for the
        owner, when two or more of its differences carry a final ruling, when a difference without a final ruling
        changes a plan, a score, a dollar figure, access or stored history, or when its only difference carries a final
        ruling. With exactly one final ruling in the family a third reader settles it but may not change that ruling
        ('mixed'; what cannot be settled that way is escalated). With none, a third reader settles it."""
        nfin, owner, mat = 0, False, False
        for g in gs:
            e = render.effective(g, recs, adj, thr)
            fin = any(m in adj for m in g['members'])
            nfin += 1 if fin else 0
            owner = owner or bool(e.get('needs_owner'))
            if not fin and e.get('class') == 'BEHAVIOR' and e.get('matter') in MAT:
                mat = True
        if owner or mat or nfin >= 2 or (nfin == 1 and len(gs) == 1):
            return 'final'
        return 'mixed' if nfin == 1 else 'third'
    ing, cross = {'final': [], 'third': [], 'mixed': []}, {'final': [], 'third': [], 'mixed': []}
    xcases = []
    for c in cases:
        ids = []
        for x in c.get('ids', []):
            if x in gid and gid[x] not in ids:
                ids.append(gid[x])
        if not ids:
            continue
        if c.get('in_group'):
            g = G[ids[0]]
            e = render.effective(g, recs, adj, thr)
            if e.get('reconciled') or not e.get('unchecked'):
                continue
            if ('ONE', (g['id'],)) in cut:
                continue
            ing[level([g])].append(([g], c.get('why', '')))
        else:
            xcases.append((ids, c.get('why', '')))
    # Cases across differences that share a difference are one family: one judge settles the family once, so that no
    # difference is ruled on twice in different packets.
    par = {}

    def find(x):
        par.setdefault(x, x)
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for ids, _ in xcases:
        for i in ids:
            par[find(ids[0])] = find(i)
    fam = {}
    for ids, why in xcases:
        f_ = fam.setdefault(find(ids[0]), {'ids': [], 'why': []})
        for i in ids:
            if i not in f_['ids']:
                f_['ids'].append(i)
        if why and why not in f_['why']:
            f_['why'].append(why)
    for f_ in sorted(fam.values(), key=lambda f_: (-len(f_['ids']), f_['ids'])):
        ids = f_['ids']
        if ('DIF', tuple(sorted(ids))) in cut and not recut:
            continue
        gs = [G[i] for i in ids]
        why = f_['why'][0] if len(f_['why']) == 1 else '\n'.join('  (%d) %s' % (n, w) for n, w in enumerate(f_['why'], 1))
        cross[level_x(gs)].append((gs, why))
    for lv in ('final', 'mixed', 'third'):
        print('for a %s: %d case(s) inside one folded difference, %d case(s) across differences' % (
            {'final': 'final judge', 'third': 'third reader',
             'mixed': 'third reader bound by the one final ruling in the case'}[lv], len(ing[lv]), len(cross[lv])))
        if dry:
            for gs, why in cross[lv]:
                print('   %2d difference(s): %s' % (len(gs), ' '.join(g['id'] for g in gs)))
            continue
        if ing[lv]:
            _write_rpackets(ing[lv], per_group, 'ONE DIFFERENCE, SEVERAL RULINGS')
        if cross[lv]:
            _write_cpackets(cross[lv], per_cross)
    return 0


def compact_text(g, recs, done):
    """One group in brief for a cross-group consistency case: what it says, how it is ruled now, its correction."""
    import render  # noqa: E402
    e = render.effective(g, recs, done)
    L = ['=' * 112]
    L.append('GROUP %s   reports: %s   class=%s matter=%s   %s' % (
        g['id'], ', '.join(g['members']), e['class'], e['matter'],
        ('FINAL RULING: ' + e['final']) if e.get('final') else
        ('no final ruling; third reading: %s' % e['third']) if e.get('third') else 'no final ruling (second reader: %s)' % e['status']))
    L.append('TITLE: ' + e['title'])
    for nm in ('a', 'b'):
        s_ = e[nm]
        L.append('SIDE %s: %s lines %s%s' % (nm.upper(), s_.get('file'), s_.get('lines') or '-',
                                           ('   absent: ' + str(s_.get('absent'))[:300]) if s_.get('absent') else ''))
        if (s_.get('quote') or '').strip():
            L.append('   quoted: ' + s_['quote'].strip()[:600])
    if e.get('plain'):
        L.append('IN PLAIN WORDS: ' + e['plain'])
    L.append('RECOMMENDED READING NOW: %s   needs_owner=%s%s' % (e.get('recommend'), e['needs_owner'],
                                                               ('   owner_kind=' + e['owner_kind']) if e.get('owner_kind') else ''))
    for k, lab in (('basis', 'BASIS'), ('owner_question', 'QUESTION FOR THE OWNER'), ('default_in_force', 'DEFAULT IN FORCE'),
                   ('correction', 'CORRECTION NOW PROPOSED'), ('final_reason', 'FINAL JUDGE, REASON'),
                   ('third_reason', 'THIRD READER, REASON'), ('reason', 'SECOND READER, REASON')):
        if e.get(k):
            L.append('%s: %s' % (lab, str(e[k]).strip()[:3200]))
    cur = next((done[m] for m in [e.get('ruled_as')] if m and m in done and e.get('ruled_kind') == 'final'), None)
    if cur:
        o = {k: cur[k] for k in RULING_KEYS if k in cur}
        if e.get('correction') and cur.get('ruling') != 'DOES_NOT_STAND':
            o['correction'] = e['correction']      # as shown: with the corrections kept from other rulings of the group
        L.append('CURRENT RULING OBJECT (to change this difference, copy it, keep its "id", and change only what must change): ' + json.dumps(
            o, ensure_ascii=False))
    else:
        thr_ = THIRD if THIRD is not None else third_readings()
        t = thr_.get(e.get('ruled_as')) if e.get('ruled_kind') == 'third' else None
        if t and not any(str(x).startswith('third_reader_disagrees') for x in e.get('flags', [])):
            o = {k: t[k] for k in RULING_KEYS if k in t and k != 'id'}
            if e.get('correction') and t.get('ruling') != 'DOES_NOT_STAND':
                o['correction'] = e['correction']
            L.append('NO FINAL RULING YET; THE VIEW IN FORCE IS THE THIRD READING. To change this difference write a complete '
                     'ruling with "id": "%s" (its "A" and "B" are the two sides shown above); you may start from the third '
                     'reader\'s object: ' % e.get('sides_of', g['id']) + json.dumps(o, ensure_ascii=False))
        else:
            L.append('NO FINAL RULING YET; THE VIEW IN FORCE IS THE SECOND READER\'S. To change this difference write a complete '
                     'ruling with "id": "%s" (its "A" and "B" are the two sides shown above).' % e.get('sides_of', g['id']))
    return '\n'.join(L)


def _write_cpackets(clusters, per):
    reg = load_reg()
    recs = reg['records']
    done = adjudications()
    d = os.path.join(OUT, 'adj')
    os.makedirs(d, exist_ok=True)
    nb = max([int(m.group(1)) for m in (re.fullmatch(r'rbatch_(\d+)\.json', f) for f in os.listdir(d)) if m] or [0])
    first = nb + 1
    kind = 'DIFFERENT DIFFERENCES WHOSE RULINGS OR CORRECTIONS MAY NOT STAND TOGETHER'
    chunks, cur, load_ = [], [], 0
    for gs, why in clusters:                 # at most `per` cases and about nine differences to a packet
        if cur and (len(cur) >= per or load_ + len(gs) > 9):
            chunks.append(cur)
            cur, load_ = [], 0
        cur.append((gs, why))
        load_ += len(gs)
    if cur:
        chunks.append(cur)
    tog = []
    tp = os.path.join(OUT, 'consistency', 'together.json')
    if os.path.exists(tp):
        tog = json.load(open(tp, encoding='utf-8'))
    for chunk in chunks:
        nb += 1
        with open(os.path.join(d, 'rbatch_%03d.json' % nb), 'w', encoding='utf-8') as f:
            json.dump([{'ids': [g['id'] for g in gs], 'why': why, 'kind': kind} for gs, why in chunk], f, ensure_ascii=False, indent=1)
        with open(os.path.join(d, 'rpacket_%03d.txt' % nb), 'w', encoding='utf-8') as f:
            f.write('# Reconciliation packet %03d: %d case(s)\n' % (nb, len(chunk)))
            for n, (gs, why) in enumerate(chunk, 1):
                f.write('\n\n' + '#' * 112 + '\nCASE %d of %d   (%s)\nWHY IT IS HERE: %s\nGROUPS IN THIS CASE: %s\n' % (
                    n, len(chunk), kind, why, ', '.join(g['id'] for g in gs)))
                for g in gs:
                    f.write('\n' + compact_text(g, recs, done) + '\n')
                ids_ = {g['id'] for g in gs}
                ov = [t for t in tog if len(ids_ & set(t.get('ids', []))) >= 1 and len(t.get('ids', [])) > 1]
                if ov:
                    f.write('\n' + '-' * 112 + '\nEDITS OF THE SAME LINES ALREADY FOUND (for information: a checker found that these corrections edit '
                            'the same lines and can be applied as ONE combined edit; they are not in dispute. Where your ruling changes '
                            'one of these lines, keep the combined edit workable and say so):\n')
                    for t in ov:
                        f.write('- %s   %s lines %s: %s%s\n' % (', '.join(t.get('ids', [])), t.get('file', ''), t.get('lines', ''),
                                                               str(t.get('why', '')).strip()[:900],
                                                               ('   COMBINED: ' + str(t['combined']).strip()[:900]) if t.get('combined') else ''))
    print('new reconciliation batches: %s' % (' '.join('%03d' % k for k in range(first, nb + 1)) or 'none'))
    return 0


def cmd_conflict_select(path, per=3):
    """FILE = JSON array of {"ids": [...], "why": "..."}: differences whose corrections or rulings cannot stand
    together -> reconciliation packets (one case per entry)."""
    reg = cmd_merge(quiet=True)
    gid = {m: g['id'] for g in reg['groups'] for m in g['members']}
    G = {g['id']: g for g in reg['groups']}
    clusters = []
    for c in json.load(open(path, encoding='utf-8')):
        ids = []
        for x in c['ids']:
            if x not in gid:
                print('unknown id %r skipped' % x)
                continue
            if gid[x] not in ids:
                ids.append(gid[x])
        if len(ids) >= 1:
            clusters.append(([G[i] for i in ids], c.get('why', '')))
    return _write_cpackets(clusters, per)


def cmd_adj_status():
    reg = cmd_merge(quiet=True)
    recs = reg['records']
    done = adjudications()
    todo = [g for g in reg['groups'] if why_selected(g) and not any(m in done for m in g['members'])]
    ruled = [g for g in reg['groups'] if any(m in done for m in g['members'])]
    print('final rulings: %d; selected groups still without one: %d' % (len(ruled), len(todo)))
    thr = third_readings()
    if thr:
        tg = [g for g in reg['groups'] if any(m in thr for m in g['members'])]
        dis = [g for g in tg if third_disagrees(g, recs, thr)]
        print('third readings: %d group(s); the third reader disagrees with the second in %d (sent to the final judge; %d of them ruled)' % (
            len(tg), len(dis), sum(1 for g in dis if any(m in done for m in g['members']))))
    names = {1: 'owner decisions and reader disagreements', 2: 'plan / score / money', 3: 'access / stored history', 4: 'samples'}
    for t in (1, 2, 3, 4):
        tt = [g for g in todo if tier_of(g) == t]
        ready = [g for g in tt if not any(recs[m]['status'] == 'UNJUDGED' for m in g['members'])]
        print('   tier %d (%s): ruled %d, still open %d (of which ready for a ruling: %d)' % (
            t, names[t], sum(1 for g in ruled if tier_of(g) in (t,) or (t == 4 and tier_of(g) == 0)), len(tt), len(ready)))
    return 0


def cmd_same_as(apply=False, third=False):
    """Pairs the final reader called the same difference and that are not yet folded together. With --apply each pair
    is folded (recorded in out/merges.jsonl with the judge's group as the reason)."""
    reg = cmd_merge(quiet=True)
    recs = reg['records']
    gid = {m: g['id'] for g in reg['groups'] for m in g['members']}
    n = 0
    seen = set()
    split = {x.get('id') for x in sc.jl_read(os.path.join(OUT, 'splits.jsonl'))}
    src = [(aid, a, 'final judge') for aid, a in adjudications().items()]
    if third:
        src += [(aid, a, 'third reader') for aid, a in third_readings().items()]
    for aid, a, who in src:
        sa = a.get('same_as') or []
        if isinstance(sa, str):
            sa = [sa]
        for x in sa:
            if gid.get(aid) and gid.get(x) and gid[aid] != gid[x]:
                key = tuple(sorted((gid[aid], gid[x])))
                if key in seen:
                    continue
                seen.add(key)
                if aid in split or x in split:
                    print('(not folded: %s or %s was split out by a final judge)' % (aid, x))
                    continue
                n += 1
                print('%s  ==  %s   (%s of %s)' % (gid[aid], gid[x], who, aid))
                print('    %s' % recs[gid[aid]]['title'][:200])
                print('    %s' % recs[gid[x]]['title'][:200])
                if apply:
                    sc.jl_append(os.path.join(OUT, 'merges.jsonl'),
                                 {'ids': [aid, x], 'why': 'the %s of %s ruled these the same difference' % (who, aid)})
    print('%d proposal(s) %s' % (n, 'folded' if apply else 'not yet folded'))
    return 0


def cmd_merge_add(ids, why):
    reg = load_reg()
    known = {m for g in reg['groups'] for m in g['members']}
    bad = [x for x in ids if x not in known]
    if bad or len(ids) < 2:
        print('unknown id(s) %s (need at least two known ids)' % bad)
        return 1
    sc.jl_append(os.path.join(OUT, 'merges.jsonl'), {'ids': ids, 'why': why})
    print('folded together: %s' % ' '.join(ids))
    return 0


def cmd_split(rid, why, hard=False):
    reg = load_reg()
    known = {m for g in reg['groups'] for m in g['members']}
    if rid not in known:
        print('unknown id %r' % rid)
        return 1
    o = {'id': rid, 'why': why}
    if hard:
        o['hard'] = True
        o['merges_before'] = len(list(sc.jl_read(os.path.join(OUT, 'merges.jsonl'))))
    sc.jl_append(os.path.join(OUT, 'splits.jsonl'), o)
    print('%s will no longer be folded with reports that only share its passages%s' % (
        rid, ' and is taken out of the folds recorded so far' if hard else ''))
    return 0


def reliability(reg=None):
    """How often did the final ruling uphold the earlier readers? By reason for selection: the groups judged because
    readers disagreed or asked for the owner, the groups judged because they change behavior, and the two random samples
    (one of findings that stood and were not otherwise selected, one of refuted findings). A ruling is compared with the
    second reader's view of the same report, so that "A" and "B" mean the same thing on both sides."""
    reg = reg or load_reg()
    recs = reg['records']
    gid = {m: g for g in reg['groups'] for m in g['members']}
    done = adjudications()
    why = {}
    d = os.path.join(OUT, 'adj')
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if re.fullmatch(r'batch_\d+\.json', f):
            for x in json.load(open(os.path.join(d, f), encoding='utf-8')):
                why[x['id']] = x['why']
    names = ('disputed_or_owner', 'third_reader_disagreed', 'behavior_plan_score_money', 'behavior_access_history',
             'sample_stand', 'sample_refuted', 'other')
    out = {k: {'n': 0, 'stands': 0, 'partly': 0, 'does_not_stand': 0, 'recommend_changed': 0, 'class_changed': 0,
               'owner_removed': 0, 'owner_added': 0} for k in names}
    for aid, a in done.items():
        g = gid.get(aid)
        if not g or a.get('reconciles'):
            continue
        w = why.get(aid) or next((why[m] for m in g['members'] if m in why), [])
        if any(x.startswith('third reader disagrees') for x in w):
            b = 'third_reader_disagreed'
        elif any('sample of refuted' in x for x in w):
            b = 'sample_refuted'
        elif any('sample of the remaining' in x for x in w):
            b = 'sample_stand'
        elif any(('owner must decide' in x) or ('disagree' in x) or ('recommend different' in x) for x in w):
            b = 'disputed_or_owner'
        elif any(x.startswith('behavior-changing') and x.split(':')[-1].strip() in ('PLAN', 'SCORE', 'MONEY') for x in w):
            b = 'behavior_plan_score_money'
        elif any(x.startswith('behavior-changing') for x in w):
            b = 'behavior_access_history'
        else:
            b = 'other'
        o = out[b]
        o['n'] += 1
        o[{'STANDS': 'stands', 'PARTLY': 'partly', 'DOES_NOT_STAND': 'does_not_stand'}[a['ruling']]] += 1
        r = recs.get(aid)
        if a['ruling'] != 'DOES_NOT_STAND' and r and r.get('status') != 'REFUTED':
            fa = winner_place(dict(r, recommend=a.get('recommend')))
            if fa != winner_place(r):
                o['recommend_changed'] += 1
            if a.get('class') != r.get('class'):
                o['class_changed'] += 1
            was = any(recs[m].get('needs_owner') for m in g['members'] if recs[m]['status'] != 'REFUTED')
            if was and not a.get('needs_owner'):
                o['owner_removed'] += 1
            if a.get('needs_owner') and not was:
                o['owner_added'] += 1
    out['reconciling_rulings'] = sum(1 for a in done.values() if a.get('reconciles'))
    return out


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        sys.exit(0)
    if a[0] == 'merge':
        cmd_merge()
    elif a[0] == 'select':
        per = int(a[a.index('--per') + 1]) if '--per' in a else 12
        only = set(a[a.index('--units') + 1].split(',')) if '--units' in a else None
        tiers = set(int(x) for x in a[a.index('--tiers') + 1].split(',')) if '--tiers' in a else None
        sys.exit(cmd_select(per, only, tiers))
    elif a[0] == 'select-third':
        sys.exit(cmd_select_third(int(a[a.index('--per') + 1]) if '--per' in a else 10, editorial='--editorial' in a))
    elif a[0] == 'adjudicate':
        sys.exit(cmd_adjudicate(a[1], third='--third' in a))
    elif a[0] == 'adj-status':
        sys.exit(cmd_adj_status())
    elif a[0] == 'same-as':
        sys.exit(cmd_same_as(apply='--apply' in a, third='--third' in a))
    elif a[0] == 'reconcile-select':
        sys.exit(cmd_reconcile_select(int(a[a.index('--per') + 1]) if '--per' in a else 4,
                                      int(a[a.index('--per-cross') + 1]) if '--per-cross' in a else 3, '--dry' in a, '--recut' in a))
    elif a[0] == 'conflict-select':
        sys.exit(cmd_conflict_select(a[1], int(a[a.index('--per') + 1]) if '--per' in a else 3))
    elif a[0] == 'split':
        sys.exit(cmd_split(a[1], ' '.join(x[4:] for x in a[2:] if x.startswith('why=')), hard='--hard' in a))
    elif a[0] == 'merge-add':
        sys.exit(cmd_merge_add([x for x in a[1:] if not x.startswith('why=')], ' '.join(x[4:] for x in a[1:] if x.startswith('why='))))
    elif a[0] == 'seen':
        sys.exit(cmd_seen())
    elif a[0] == 'reliability':
        print(json.dumps(reliability(), indent=1, sort_keys=True))
    elif a[0] == 'render':
        import render  # noqa: E402
        sys.exit(render.main(a[1]))
    else:
        print('unknown command %r' % a[0])
        sys.exit(2)
