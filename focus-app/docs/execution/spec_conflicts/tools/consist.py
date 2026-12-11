#!/usr/bin/env python3
"""The consistency pass of the register: the inputs for the readers who look for rulings and corrections that cannot
stand together, and the collection of their answers.

  consist.py letters [--per 40]          out/consistency/letters_NN.txt   every difference with a recommended side, in brief
  consist.py pages RENDER [--size 90000] out/consistency/pages.json       the per-file correction pages, cut into chunks
  consist.py groups [--per 5]            out/consistency/groups_NN.txt    folded differences whose rulings were written apart
  consist.py clusters [--per 5]          out/consistency/clusters_NN.txt  differences a judge asked to keep in agreement
  consist.py collect                     gather the readers' answers into out/consistency/
                                         to_reconcile.json (sent back for a reconciling ruling), together.json (edits of
                                         the same lines that must be applied as one), compatible.json (folded differences
                                         whose rulings decide alike), splits_proposed.json and duplicates.json (for review)
  consist.py archive NAME                after the reconciliation of a round: move the round's inputs and answers
                                         (letters, clusters, detect, requests, pages) into out/consistency/NAME/
  consist.py round2 NAME OLD NEW [--per 40]
                                         the inputs of the confirming round. OLD and NEW are two renders of the register
                                         (before and after the reconciliation). Writes changed.json (differences whose
                                         entry is no longer what OLD showed), requests_r2.json (every case of round NAME
                                         that went to a reconciling judge, and every set of edits or duplicates of that
                                         round that touches a changed difference: to be checked again), carried.json (the
                                         sets of that round whose differences were not ruled on again: kept as they are)
                                         and the letters chunks of the changed differences only

Each of the first four prints the list of chunk numbers it wrote. Standard library only."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sc  # noqa: E402
import consolidate as co  # noqa: E402
import render  # noqa: E402

OUTC = os.path.join(co.OUT, 'consistency')


def load():
    reg = co.cmd_merge(quiet=True)
    recs = reg['records']
    adj = co.adjudications()
    thr = co.third_readings()
    G = {g['id']: g for g in reg['groups']}
    gid = {m: g['id'] for g in reg['groups'] for m in g['members']}
    return reg, recs, adj, thr, G, gid


def clear(prefix):
    os.makedirs(OUTC, exist_ok=True)
    if prefix == 'groups':
        return        # the group check runs in rounds (chunk names carry the round); earlier inputs are kept
    for f in os.listdir(OUTC):
        if re.fullmatch(prefix + r'_\d+\.txt', f):
            os.remove(os.path.join(OUTC, f))


def side_line(nm, s, n=360):
    t = 'SIDE %s: %s lines %s' % (nm, s.get('file'), s.get('lines') or '-')
    if s.get('absent'):
        t += '   (absent: %s)' % str(s.get('absent'))[:200]
    q = (s.get('quote') or '').strip()
    if q:
        t += '\n   quoted: ' + re.sub(r'\s+', ' ', q)[:n]
    return t


def cmd_letters(per, only=None):
    reg, recs, adj, thr, G, gid = load()
    clear('letters')
    blocks = []
    for g in reg['groups']:
        e = render.effective(g, recs, adj, thr)
        if e['status'] == 'REFUTED' or e.get('recommend') not in ('A', 'B'):
            continue
        if only is not None and e['id'] not in only:
            continue
        L = ['### %s   [%s]   %s / %s%s' % (e['id'], render.checked_text(e), e['class'], e['matter'],
                                           '   OWNER QUESTION' if e['needs_owner'] else '')]
        L.append('TITLE: ' + e['title'])
        L.append(side_line('A', e['a']))
        L.append(side_line('B', e['b']))
        L.append('RECOMMENDED: %s = keep what %s says' % (e['recommend'], (e['a'] if e['recommend'] == 'A' else e['b']).get('file')))
        if e.get('plain'):
            L.append('IN PLAIN WORDS: ' + e['plain'][:500])
        L.append('BASIS: ' + str(e.get('basis', ''))[:800])
        L.append('CORRECTION: ' + str(e.get('correction', ''))[:1400])
        blocks.append((e['a'].get('file') or '', e['id'], '\n'.join(L)))
    blocks.sort()
    out = []
    for k in range(0, len(blocks), per):
        n = '%02d' % (k // per + 1)
        with open(os.path.join(OUTC, 'letters_%s.txt' % n), 'w', encoding='utf-8') as f:
            f.write('# Letters check %s: %d entries\n\n' % (n, len(blocks[k:k + per])))
            f.write('\n\n'.join(b[2] for b in blocks[k:k + per]) + '\n')
        out.append(n)
    print('letters: %d entries with a recommended side in %d chunk(s): %s' % (len(blocks), len(out), ' '.join(out)))
    return out


def cmd_pages(rdir, size):
    d = os.path.join(rdir, 'spec_conflicts', 'corrections')
    files = sorted(f for f in os.listdir(d) if f.endswith('.md'))
    chunks, cur, tot = [], [], 0
    for f in files:
        sz = os.path.getsize(os.path.join(d, f))
        if cur and tot + sz > size:
            chunks.append(cur)
            cur, tot = [], 0
        cur.append(os.path.join(d, f))
        tot += sz
    if cur:
        chunks.append(cur)
    pages = [{'n': '%02d' % (i + 1), 'files': c} for i, c in enumerate(chunks)]
    os.makedirs(OUTC, exist_ok=True)
    with open(os.path.join(OUTC, 'pages.json'), 'w', encoding='utf-8') as f:
        json.dump(pages, f, indent=1)
    print('pages: %d correction pages in %d chunk(s) (largest %d bytes)' % (
        len(files), len(pages), max(sum(os.path.getsize(x) for x in p['files']) for p in pages)))
    return pages


def cmd_groups(per, rnd=''):
    """Folded differences whose ruling in force was written without sight of another ruling of the group, or of a
    report of the group that nobody ruled on: do the rulings decide the same thing, and is every report covered?"""
    reg, recs, adj, thr, G, gid = load()
    clear('groups')
    cases, index = [], {}
    # folded differences a checker already found to need ONE new ruling wait for the reconciling judge; they are not
    # given out again as long as their reports and rulings are the ones that were compared
    waiting = {}
    p = os.path.join(OUTC, 'to_reconcile.json')
    if os.path.exists(p):
        for x in json.load(open(p, encoding='utf-8')):
            if x.get('in_group') and x.get('ids'):
                waiting[x['ids'][0]] = (sorted(x.get('members') or []), sorted(x.get('rulings') or []))
    for g in reg['groups']:
        e = render.effective(g, recs, adj, thr)
        if not e.get('unchecked') or e.get('reconciled'):
            continue
        R = co.group_rulings(g, adj, thr)
        if waiting.get(g['id']) == (sorted(g['members']), render.ruling_keys(R)):
            continue
        seen = co.seen_map()
        L = ['#' * 100, 'DIFFERENCE %s   reports folded into it: %s' % (g['id'], ', '.join(g['members'])),
             'THE RULING THE REGISTER WOULD SHOW: the %s on report %s' % (
                 'final ruling' if e.get('ruled_kind') == 'final' else 'third reading', e.get('ruled_as')),
             'NOT YET COMPARED WITH IT: ' + ', '.join(e['unchecked'])]
        dis = [x for x in e.get('flags', []) if str(x).startswith(('rulings_disagree', 'unseen_report'))]
        if dis:
            L.append('A PROGRAM NOTICED: ' + '; '.join(dis))
        rk = {m: (r, k) for m, r, k in R}
        for m in g['members']:
            r = recs[m]
            L.append('-' * 100)
            L.append('REPORT %s   (second reader: %s%s)' % (m, r.get('status'), '' if r.get('status') == 'REFUTED' else
                                                           ', recommended %s' % r.get('recommend')))
            L.append('TITLE: ' + r['title'][:400])
            L.append(side_line('A', r['a'], 420))
            L.append(side_line('B', r['b'], 420))
            for o in (r.get('others') or [])[:4]:
                L.append('   also cited (%s): %s lines %s' % (o.get('agrees', o.get('agrees_with', '?')), o.get('file'), o.get('lines')))
            if m in rk:
                rr, k = rk[m]
                sm = seen.get((k, m)) or {}
                L.append(co.ruling_text(m, rr, k))
                L.append('   (written in sight of the reports: %s%s)' % (
                    ', '.join(sm.get('reports') or [m]),
                    ('; and of the third readings on: ' + ', '.join(sm['thirds'])) if sm.get('thirds') else ''))
            else:
                L.append('NO RULING WAS WRITTEN ON THIS REPORT. What its second reader left:')
                for k_, lab in (('reason', 'reason'), ('basis', 'basis'), ('correction', 'proposed correction')):
                    if r.get(k_):
                        L.append('   %s: %s' % (lab, str(r[k_]).strip()[:1200]))
        cases.append((g['id'], '\n'.join(L)))
        index[g['id']] = {'members': list(g['members']), 'rulings': render.ruling_keys(R), 'shown': e.get('ruled_as')}
    out = []
    for k in range(0, len(cases), per):
        n = '%s%02d' % (rnd, k // per + 1)
        with open(os.path.join(OUTC, 'groups_%s.txt' % n), 'w', encoding='utf-8') as f:
            f.write('# Folded differences whose rulings were written apart, chunk %s: %d case(s)\n\n' % (n, len(cases[k:k + per])))
            f.write('\n\n'.join(c[1] for c in cases[k:k + per]) + '\n')
        # what each case of the chunk showed (reports and rulings): an answer is read against exactly this
        with open(os.path.join(OUTC, 'groups_%s.idx.json' % n), 'w', encoding='utf-8') as f:
            json.dump({c[0]: index[c[0]] for c in cases[k:k + per]}, f, ensure_ascii=False, indent=1)
        out.append(n)
    print('groups: %d folded difference(s) to compare in %d chunk(s): %s' % (len(cases), len(out), ' '.join(out)))
    return out


def requests():
    out = []
    for f in sorted(os.listdir(OUTC)) if os.path.isdir(OUTC) else []:
        if re.fullmatch(r'requests_\w+\.json', f):
            for r in json.load(open(os.path.join(OUTC, f), encoding='utf-8')):
                r['_file'] = f
                out.append(r)
    return out


def cmd_clusters(per):
    reg, recs, adj, thr, G, gid = load()
    clear('clusters')
    cases = {}
    for r in requests():
        if r.get('relation') not in ('MUST_AGREE', 'APPLY_TOGETHER', 'SAME_DIFFERENCE'):
            continue
        gs = []
        for x in r.get('ids', []):
            if x in gid and gid[x] not in gs:
                gs.append(gid[x])
        if len(gs) < 2:
            continue     # one difference: handled by the check of folded differences
        key = tuple(sorted(gs))
        c = cases.setdefault(key, {'groups': gs, 'asks': []})
        c['asks'].append('%s (%s, ids %s): %s' % (r.get('from'), r.get('relation'), ', '.join(r.get('ids', [])), r.get('what', '')))
    blocks = []
    index = []
    for i, (key, c) in enumerate(sorted(cases.items()), 1):
        L = ['#' * 100, 'CASE %03d   differences: %s' % (i, ', '.join(c['groups'])), 'WHAT THE JUDGES ASKED:']
        L += ['  - ' + a for a in c['asks']]
        for x in c['groups']:
            L.append(co.compact_text(G[x], recs, adj))
        blocks.append('\n'.join(L))
        index.append({'case': '%03d' % i, 'ids': c['groups'], 'asks': c['asks']})
    out = []
    for k in range(0, len(blocks), per):
        n = '%02d' % (k // per + 1)
        with open(os.path.join(OUTC, 'clusters_%s.txt' % n), 'w', encoding='utf-8') as f:
            f.write('# Differences the judges asked to keep in agreement, chunk %s: %d case(s)\n\n' % (n, len(blocks[k:k + per])))
            f.write('\n\n'.join(blocks[k:k + per]) + '\n')
        out.append(n)
    with open(os.path.join(OUTC, 'clusters_index.json'), 'w', encoding='utf-8') as f:
        json.dump(index, f, ensure_ascii=False, indent=1)
    print('clusters: %d case(s) from the judges\' requests in %d chunk(s): %s' % (len(blocks), len(out), ' '.join(out)))
    return out


def answers(prefix):
    out = []
    for f in sorted(os.listdir(OUTC)):
        if re.fullmatch(prefix + r'_\w+\.json', f):
            try:
                v = json.load(open(os.path.join(OUTC, f), encoding='utf-8'))
            except Exception as ex:
                print('cannot load %s: %s' % (f, ex))
                continue
            for x in v if isinstance(v, list) else []:
                if isinstance(x, dict):
                    x['_file'] = f
                    out.append(x)
    return out


def cmd_collect():
    reg, recs, adj, thr, G, gid = load()

    def groups_of(ids):
        gs = []
        for x in ids or []:
            if x in gid and gid[x] not in gs:
                gs.append(gid[x])
        return gs
    rec, tog, dup, comp = [], [], [], []
    seen = set()

    def add(lst, ids, why, extra=None):
        gs = groups_of(ids)
        if not gs:
            return
        key = (id(lst), tuple(sorted(gs)))
        if key in seen:
            for x in lst:
                if tuple(sorted(x['ids'])) == tuple(sorted(gs)):
                    x['why'] += ' || ' + why
            return
        seen.add(key)
        o = {'ids': gs, 'why': why}
        o.update(extra or {})
        lst.append(o)
    # 1. recommended side against the entry's own text
    for x in answers('lettersv'):
        if x.get('id'):
            add(rec, [x['id']], 'LETTER CHECK (%s): %s' % (x.get('problem', '?'), x.get('what', '')))
    # 2. corrections that collide in one specification file
    for x in answers('detect'):
        k = x.get('kind')
        why = '%s in %s lines %s: %s%s' % (k, x.get('file'), x.get('lines'), x.get('what', ''),
                                           (' SUGGESTED: ' + x['suggest']) if x.get('suggest') else '')
        gs = groups_of(x.get('ids'))
        if k in ('INCOMPATIBLE', 'OWNER_PREEMPTED'):
            add(rec, x.get('ids'), why)
        elif k == 'OVERLAP' and len(gs) > 1:
            add(tog, x.get('ids'), x.get('what', ''), {'file': x.get('file'), 'lines': x.get('lines'), 'combined': x.get('suggest', '')})
        elif k == 'DUPLICATE' and len(gs) > 1:
            add(dup, x.get('ids'), why)
    # 3. what the judges asked to keep in agreement
    idx = {}
    p = os.path.join(OUTC, 'clusters_index.json')
    if os.path.exists(p):
        idx = {c['case']: c for c in json.load(open(p, encoding='utf-8'))}
    for x in answers('clustersv'):
        c = idx.get(str(x.get('case', '')).zfill(3))
        ids = x.get('ids') or (c or {}).get('ids')
        v = x.get('verdict')
        if v == 'DISAGREE':
            add(rec, ids, 'JUDGES ASKED FOR AGREEMENT AND THE RULINGS DO NOT AGREE: %s' % x.get('what', ''))
        elif v == 'TOGETHER':
            add(tog, ids, x.get('what', ''), {'file': x.get('file', ''), 'lines': x.get('lines', ''), 'combined': x.get('combined', '')})
        elif v == 'SAME':
            add(dup, ids, 'a judge and the checker say these are one difference: %s' % x.get('what', ''))
    # 3a. sets of an earlier round whose differences have not been ruled on again (written by `round2`): kept as they
    #     were, unless this round found the same set again
    p = os.path.join(OUTC, 'carried.json')
    if os.path.exists(p):
        for x in json.load(open(p, encoding='utf-8')):
            lst = tog if x.get('list') == 'together' else dup
            gs = groups_of(x.get('ids'))
            if len(gs) < 2 or (id(lst), tuple(sorted(gs))) in seen:
                continue
            add(lst, x.get('ids'), x.get('why', ''), {k: v for k, v in x.items() if k not in ('ids', 'why', 'list')})
    # 4. folded differences whose rulings were written apart. Each answer file groupsv_<chunk>.json is read against
    #    groups_<chunk>.idx.json (the reports and rulings its cases showed); a later round replaces an earlier answer
    #    for the same difference; an answer whose reports or rulings are no longer the present ones is dropped.
    old_comp = []
    p = os.path.join(OUTC, 'compatible.json')
    if os.path.exists(p):
        old_comp = json.load(open(p, encoding='utf-8'))
    now = {}
    for g_ in reg['groups']:
        now[g_['id']] = (sorted(g_['members']), render.ruling_keys(co.group_rulings(g_, adj, thr)))
    latest = {}
    files = [f for f in os.listdir(OUTC) if re.fullmatch(r'groupsv_\w+\.json', f)]
    for f in sorted(files, key=lambda f: (os.path.getmtime(os.path.join(OUTC, f)), f)):
        ip = os.path.join(OUTC, 'groups_%s.idx.json' % f[len('groupsv_'):-len('.json')])
        if not os.path.exists(ip):
            print('no index for %s: skipped' % f)
            continue
        idx_ = json.load(open(ip, encoding='utf-8'))
        try:
            v_ = json.load(open(os.path.join(OUTC, f), encoding='utf-8'))
        except Exception as ex:
            print('cannot load %s: %s' % (f, ex))
            continue
        for x in v_ if isinstance(v_, list) else []:
            if isinstance(x, dict) and x.get('id') in idx_:
                latest[x['id']] = (x, idx_[x['id']])
    splits = []
    done_ids = set()
    stale = 0
    for g, (x, st) in sorted(latest.items()):
        if now.get(g) != (sorted(st['members']), sorted(st['rulings'])):
            stale += 1
            continue
        done_ids.add(g)
        v = x.get('verdict')
        if v == 'REAL':
            add(rec, [g], 'ONE DIFFERENCE, SEVERAL RULINGS OR REPORTS THAT ARE NOT DECIDED ALIKE: %s' % x.get('what', ''),
                {'in_group': True, 'members': st['members'], 'rulings': st['rulings']})
        elif v == 'COVERED':
            also = x.get('also') or []
            if isinstance(also, str):
                also = [y for y in re.split(r'[\s,;]+', also) if y]
            comp.append({'id': g, 'show': x.get('show') or st.get('shown') or '', 'also': also, 'why': x.get('what', ''),
                         'members': st['members'], 'rulings': st['rulings']})
        elif v == 'NOT_SAME':
            sp = x.get('split') or []
            if isinstance(sp, str):
                sp = [y for y in re.split(r'[\s,;]+', sp) if y]
            splits.append({'id': g, 'split': sp, 'why': x.get('what', ''), 'members': st['members']})
    if stale:
        print('%d answer(s) of the group check no longer match the present reports and rulings of their difference: dropped' % stale)
    have = {c['id'] for c in comp}
    comp += [c for c in old_comp if c.get('id') not in have and c.get('id') not in done_ids]
    with open(os.path.join(OUTC, 'splits_proposed.json'), 'w', encoding='utf-8') as f:
        json.dump(splits, f, ensure_ascii=False, indent=1)
    for name, lst in (('to_reconcile.json', rec), ('together.json', tog), ('duplicates.json', dup), ('compatible.json', comp)):
        with open(os.path.join(OUTC, name), 'w', encoding='utf-8') as f:
            json.dump(lst, f, ensure_ascii=False, indent=1)
    print('collected: %d case(s) to reconcile (%d inside one folded difference), %d sets of edits to apply together, %d possible '
          'duplicates, %d folded difference(s) whose rulings decide alike, %d proposed split(s)' % (
              len(rec), sum(1 for x in rec if x.get('in_group')), len(tog), len(dup), len(comp), len(splits)))
    return 0


ROUND_FILES = re.compile(r'letters_\d+\.txt|lettersv_\w+\.json|clusters_\d+\.txt|clustersv_\w+\.json|clusters_index\.json|'
                         r'detect_\w+\.json|requests_\w+\.json|pages\.json|changed\.json|carried\.json|escalated_\w+\.json')


def cmd_archive(name):
    """Move the inputs and answers of a finished round of the cross-difference check into out/consistency/NAME/ and
    copy what was collected from them (to_reconcile, together, duplicates) next to them."""
    import shutil
    dst = os.path.join(OUTC, name)
    os.makedirs(dst, exist_ok=True)
    n = 0
    for f in sorted(os.listdir(OUTC)):
        if ROUND_FILES.fullmatch(f):
            os.replace(os.path.join(OUTC, f), os.path.join(dst, f))
            n += 1
    for f in ('to_reconcile.json', 'together.json', 'duplicates.json'):
        if os.path.exists(os.path.join(OUTC, f)):
            shutil.copyfile(os.path.join(OUTC, f), os.path.join(dst, f))
    print('archived %d file(s) of the finished round into out/consistency/%s/' % (n, name))
    return 0


def cmd_round2(name, old_render, new_render, per):
    src = os.path.join(OUTC, name)
    m_ = re.fullmatch(r'round(\d+)', name)
    rno = int(m_.group(1)) if m_ else 1          # the number of the finished round the requests are built from
    RL, rl = 'ROUND %d' % rno, 'round %d' % rno
    rfile = 'requests_r%d.json' % (rno + 1)

    def reg_of(r):
        return {e['id']: e for e in json.load(open(os.path.join(r, 'spec_conflicts', 'register.json'), encoding='utf-8'))['differences']}
    old, now = reg_of(old_render), reg_of(new_render)
    keys = ('recommend', 'correction', 'class', 'matter', 'needs_owner', 'title', 'plain', 'basis', 'owner_question',
            'default_in_force', 'members', 'ruled_as', 'ruled_kind')

    def norm(v):
        return re.sub(r'\s+', ' ', v).strip() if isinstance(v, str) else json.dumps(v, sort_keys=True, ensure_ascii=False)
    changed = sorted(i for i, e in now.items() if i not in old or any(norm(old[i].get(k)) != norm(e.get(k)) for k in keys))
    gone = sorted(i for i in old if i not in now)
    C = set(changed) | set(gone)
    with open(os.path.join(OUTC, 'changed.json'), 'w', encoding='utf-8') as f:
        json.dump({'changed': changed, 'no_longer_an_entry': gone}, f, indent=1)
    reqs, singles = [], []
    for x in json.load(open(os.path.join(src, 'to_reconcile.json'), encoding='utf-8')):
        if x.get('in_group'):
            continue
        if len(x.get('ids', [])) < 2:
            singles += x.get('ids', [])
            continue
        reqs.append({'from': rl + ': sent to a reconciling judge', 'ids': x['ids'], 'relation': 'MUST_AGREE',
                     'what': RL + ' FOUND WHAT FOLLOWS, AND THE DIFFERENCES WENT TO A RECONCILING JUDGE. Check against the '
                             'rulings and corrections NOW in force that it is settled: every line named has ONE text, no '
                             'correction rests on something another entry removes, and no entry takes an alternative that '
                             'an open owner question leaves open. Answer DISAGREE if any part is still open. ' + RL + ': '
                             + str(x.get('why', ''))[:2200]})
    carried = []
    for fn, rel, lab in (('together.json', 'APPLY_TOGETHER', 'together'), ('duplicates.json', 'SAME_DIFFERENCE', 'duplicates')):
        pth = os.path.join(src, fn)
        for x in json.load(open(pth, encoding='utf-8')) if os.path.exists(pth) else []:
            hit = sorted(C & set(x.get('ids', [])))
            if not hit:
                o = dict(x)
                o['list'] = lab
                carried.append(o)
                continue
            reqs.append({'from': rl + ': %s' % ('edits of the same lines, to apply as one' if lab == 'together'
                                               else 'a checker said these are one difference, reported from two places'),
                         'ids': x['ids'], 'relation': rel,
                         'what': RL + ' FOUND WHAT FOLLOWS; SINCE THEN %s %s BEEN RULED ON AGAIN. Check it against the rulings and '
                                 'corrections now in force (TOGETHER with the one combined text if the edits still meet in '
                                 'the same lines; AGREE if they no longer touch; DISAGREE if they now contradict). THEN: %s%s' % (
                                     ', '.join(hit), 'HAS' if len(hit) == 1 else 'HAVE', str(x.get('why', ''))[:1500],
                                     (' COMBINED EDIT THEN PROPOSED: ' + str(x['combined'])[:1200]) if x.get('combined') else '')})
    with open(os.path.join(OUTC, rfile), 'w', encoding='utf-8') as f:
        json.dump(reqs, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUTC, 'carried.json'), 'w', encoding='utf-8') as f:
        json.dump(carried, f, ensure_ascii=False, indent=1)
    only = set(changed) | set(singles)
    print('round2: %d difference(s) changed since the earlier render, %d no longer an entry; %d request(s) to check again '
          '-> %s; %d set(s) carried over unchanged -> carried.json' % (len(changed), len(gone), len(reqs), rfile, len(carried)))
    cmd_letters(per, only)
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        sys.exit(0)

    def opt(name, default):
        return int(a[a.index(name) + 1]) if name in a else default
    if a[0] == 'letters':
        cmd_letters(opt('--per', 40))
    elif a[0] == 'pages':
        cmd_pages(a[1], opt('--size', 90000))
    elif a[0] == 'groups':
        cmd_groups(opt('--per', 5), a[a.index('--round') + 1] if '--round' in a else '')
    elif a[0] == 'clusters':
        cmd_clusters(opt('--per', 5))
    elif a[0] == 'collect':
        sys.exit(cmd_collect())
    elif a[0] == 'archive':
        sys.exit(cmd_archive(a[1]))
    elif a[0] == 'round2':
        sys.exit(cmd_round2(a[1], a[2], a[3], opt('--per', 40)))
    else:
        print('unknown command %r' % a[0])
        sys.exit(2)
