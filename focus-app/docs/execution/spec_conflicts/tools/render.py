#!/usr/bin/env python3
"""Render the register of specification differences (called by consolidate.py render DEST).

DEST is the application's docs/execution folder. Writes DEST/SPEC_CONFLICTS.md and DEST/spec_conflicts/
(README.md, CORRECTIONS.md, REFUTED.md, detail/<unit>.md, register.json). Standard library only.
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sc  # noqa: E402
import consolidate as co  # noqa: E402

MATTER_TEXT = {
    'PLAN': 'changes which plan is produced or accepted',
    'SCORE': 'changes a score, a grade or a ranking',
    'MONEY': 'changes a dollar figure',
    'ACCESS': 'changes who may see or do something',
    'HISTORY': 'changes what is stored, kept or may be altered',
    'INTERFACE': 'two parts of the build would not fit together (names, fields, codes, formats)',
    'NONE': 'no effect on what is built',
}
MATTER_ORDER = ('PLAN', 'SCORE', 'MONEY', 'ACCESS', 'HISTORY', 'INTERFACE', 'NONE')
MATTER_SHORT = {'PLAN': 'plan', 'SCORE': 'score', 'MONEY': 'money', 'ACCESS': 'access', 'HISTORY': 'stored history',
                'INTERFACE': 'fit between parts', 'NONE': '—'}
OWNER_KINDS = (
    ('BUSINESS', 'Decisions about how the plan, the scores, the money, access and the records work',
     'Only the owner can answer these: the answer changes what the plant sees or what is kept.'),
    ('SPECIFICATION', 'Choices about the specification and its demonstration data',
     'Two places of equal authority say different things and either would work, as long as one is chosen. The build '
     'proposes the reading in the last column and proceeds on it unless told otherwise.'),
    ('', 'Flagged for the owner by the second reader; final judgment not yet given',
     'These may still turn out to be settled by a higher authority in the specification.'),
)
KIND_TEXT = {'CONTRADICTION': 'two places disagree', 'CANNOT_PASS': 'a gate or test cannot pass as written',
             'MISSING': 'something referred to is not there', 'STALE_COUNT': 'a printed count is out of date',
             'BROKEN_REFERENCE': 'a reference points at nothing', 'WRONG_VALUE': 'a printed value is wrong when recomputed',
             'OTHER': 'other'}


def code(s, limit=None):
    s = re.sub(r'\s+', ' ', str(s)).strip()
    if limit and len(s) > limit:
        s = s[:limit].rstrip() + ' …'
    runs = re.findall(r'`+', s)
    n = max((len(r) for r in runs), default=0) + 1
    pad = ' ' if s.startswith('`') or s.endswith('`') or n > 1 else ''
    return '`' * n + pad + s + pad + '`' * n


_SC = re.compile(r'/tmp/build-session/s/\d+/scratchpad/sc')
_SPEC = '(session specification path)'


def scrub(s):
    """Paths that exist only in the build session are of no use to a reader of the register."""
    s = _SC.sub('spec_conflicts', s)
    s = re.sub(r'/tmp/build-session/[^\s"\'`),;]*', '(session scratch file)', s)
    return s.replace(_SPEC + '/', '').replace(_SPEC, '(specification root)')


def esc(s):
    """Prose inside a table cell (pipes escaped)."""
    s = re.sub(r'\s+', ' ', scrub(str(s))).strip()
    return s.replace('\\|', '|').replace('|', '\\|')


def txt(s):
    """Prose in a list item or paragraph."""
    return re.sub(r'\s+', ' ', scrub(str(s))).strip()


def first_line(spec):
    try:
        return sc.parse_lines(spec)[0][0]
    except Exception:
        return None


def ref(side, up, link=True):
    f = side.get('file', '?')
    ln = side.get('lines')
    has = bool((side.get('quote') or '').strip())
    label = f + ((':' + str(ln)) if has and ln else '')
    if not link:
        return '`%s`' % label
    n = first_line(ln) if has else None
    return '[`%s`](%s%s%s)' % (label, up, f, ('#L%d' % n) if n else '')


def side_text(side, limit):
    if (side.get('quote') or '').strip():
        return code(side['quote'], limit)
    return '*(not there — %s)*' % esc(side.get('absent', 'absent'))


_THIRD = None


_COMP = None


def facts():
    """report_facts.json: the counts and hand-written notes the ledger itself does not hold."""
    try:
        return json.load(open(os.path.join(co.ROOT, 'report_facts.json'), encoding='utf-8'))
    except Exception:
        return {}


def attention_rows(live, where):
    """Rows for the list 'settled without a question, but shown to the owner' (report_facts.json key `attention`:
    [{'id': difference id, 'what': ..., 'why': ...}]). An item whose difference no longer stands is left out."""
    by = {}
    for e in live:
        for m in e['members']:
            by[m] = e
    rows = []
    for a in facts().get('attention') or []:
        e = by.get(a.get('id'))
        if not e:
            continue
        rows.append('| [%s](%s) | %s | %s |' % (e['id'], where(e), esc(a.get('what', '')), esc(a.get('why', ''))))
    return rows


def apply_notes(live):
    """Notes on correction texts that the last judges and checkers raised and that no further reading settled
    (report_facts.json key `apply_notes`: [{'ids': [difference ids], 'note': ..., 'from': who raised it}]).
    Returns {present id: [item, ...]} and the list of items that name at least one standing difference."""
    by = {}
    for e in live:
        for m in e['members']:
            by[m] = e['id']
    per, items = {}, []
    for a in facts().get('apply_notes') or []:
        ids = []
        for i in a.get('ids') or []:
            j = by.get(i)
            if j and j not in ids:
                ids.append(j)
        if not ids:
            continue
        it = {'ids': ids, 'note': a.get('note', ''), 'from': a.get('from', '')}
        items.append(it)
        for i in ids:
            per.setdefault(i, []).append(it)
    return per, items


ATTENTION_INTRO = ['No question is asked on these: the specification\'s own order of authority settles them, and the entries say how.',
                   'They are shown here because the correction removes or changes something that the specification labels as set by',
                   'hand, or because the judge who ruled asked that the owner be shown it.', '',
                   '| id | what the correction does | why it is shown |', '| --- | --- | --- |']


def compatible(refresh=False):
    """Folded differences whose several rulings were compared by a checker and found to decide the same thing
    (out/consistency/compatible.json): {group id: {'show': report id, 'also': [report ids], 'members': [...],
    'rulings': [...]}}. An entry holds only while the group still has the members and rulings that were compared."""
    global _COMP
    if _COMP is None or refresh:
        _COMP = {}
        p = os.path.join(co.OUT, 'consistency', 'compatible.json')
        if os.path.exists(p):
            for x in json.load(open(p, encoding='utf-8')):
                _COMP[x['id']] = x
    return _COMP


def together_sets(gid):
    """Sets of differences whose corrections edit the same lines and have to be applied as ONE edit
    (out/consistency/together.json, written by the consistency pass), by the present id of each difference."""
    out = {}
    for name, lead in (('together.json', ''),
                       ('duplicates.json', 'A checker found that these entries describe the same difference, reported from two places; '
                                           'their corrections are one edit, to be applied once. ')):
        p = os.path.join(co.OUT, 'consistency', name)
        if not os.path.exists(p):
            continue
        for x in json.load(open(p, encoding='utf-8')):
            ids = []
            for i in x.get('ids', []):
                j = gid.get(i)
                if j and j not in ids:
                    ids.append(j)
            if len(ids) < 2:
                continue
            for i in ids:
                out.setdefault(i, []).append({'with': [j for j in ids if j != i], 'file': x.get('file', ''), 'lines': x.get('lines', ''),
                                              'what': lead + x.get('why', ''), 'combined': x.get('combined', ''),
                                              'same': bool(lead)})
    return out


def ruling_keys(R):
    """Stable names of the rulings in force in a group: kind:report id:position in its store."""
    return sorted('%s:%s:%d' % (k, m, r.get('_seq', -1)) for m, r, k in R)


def compat_for(g, R):
    x = compatible().get(g['id'])
    if not x or sorted(x.get('members') or []) != sorted(g['members']) or sorted(x.get('rulings') or []) != ruling_keys(R):
        return None
    return x


def effective(g, recs, adj, thr=None):
    """The view of a group that the report shows: the primary report, overridden by the ruling in force.

    Rulings in force inside a group: the final rulings of its reports, and the third readings of reports that have no
    final ruling. A final ruling outranks a third reading. Among several, the one shown is a reconciling ruling when
    there is one (it replaces the others), else the one a checker named after comparing them, else the first that
    stands and asks the owner, else the first that stands, else the first. Rulings and reports that the shown ruling
    was written without sight of are compared with it: disagreements are flagged ("rulings_disagree"), further
    corrections are kept ("ALSO"), and reports nobody ruled on are flagged ("unseen_report"); e["unchecked"] lists
    what a checker still has to compare. With third readings only, a third reader who disagrees with the second
    reader leaves the second reader's view in force until the final judge has ruled."""
    global _THIRD
    if thr is None:
        if _THIRD is None:
            _THIRD = co.third_readings()
        thr = _THIRD
    p = dict(recs[g['id']])
    e = {'id': g['id'], 'members': g['members'], 'units': g['units'], 'related': g.get('related', []), 'flags': g.get('flags', []),
         'title': p['title'], 'kind': p.get('kind', 'CONTRADICTION'), 'a': p['a'], 'b': p['b'], 'others': p.get('others') or [],
         'depends': p.get('depends', ''), 'recomputed': p.get('recomputed', ''), 'safer': p.get('safer', ''),
         'status': g['status'], 'class': g.get('class') or p.get('class'), 'matter': g.get('matter') or p.get('matter', 'NONE'),
         'recommend': p.get('recommend'), 'basis': p.get('basis', ''), 'correction': p.get('correction', ''),
         'needs_owner': bool(g.get('needs_owner')), 'owner_question': '', 'impact': p.get('impact', ''),
         'settled_by': p.get('settled_by', ''), 'reason': p.get('reason', ''), 'stages': p.get('stages') or [],
         'plain': '', 'default_in_force': '', 'final': None, 'owner_ruled': g.get('owner_ruled', ''), 'owner_kind': '',
         'sides_of': g['id']}
    if e['needs_owner']:
        e['owner_question'] = next((recs[m].get('owner_question') for m in g['members']
                                    if recs[m].get('needs_owner') and recs[m].get('owner_question')), p.get('owner_question', ''))
    R = co.group_rulings(g, adj, thr)
    if not R:
        return e
    finals = [(m, r) for m, r, k in R if k == 'final']
    kind0 = 'final' if finals else 'third'
    pool = finals or [(m, r) for m, r, k in R]
    if not finals:
        why = co.third_disagrees(g, recs, thr)
        if why:
            # waiting for the final judge: the second reader's view stays in force
            e['third'] = pool[0][1]['ruling']
            e['third_reason'] = pool[0][1].get('reason', '')
            e['flags'] = e['flags'] + ['third_reader_disagrees: ' + why]
            return e

    def rank(x):
        r = x[1]
        if r['ruling'] == 'DOES_NOT_STAND':
            return 2
        return 0 if r.get('needs_owner') else 1
    C = compat_for(g, R)
    # (among final rulings when there are any; else among third readings: a group that only third readers ruled on
    # is reconciled by a third reader who had all of them in view)
    rec_rulings = sorted([x for x in pool if x[1].get('reconciles')], key=lambda x: x[1].get('_seq', 0))
    if rec_rulings:
        # a reconciling ruling (written after rulings were compared and found to differ) replaces the others
        m0, a = rec_rulings[-1]
        e['reconciled'] = sorted(set(a.get('reconciles') or []) | {m for m, _, _ in R if m != m0})
        others = []
    else:
        m0, a = sorted(pool, key=rank)[0]
        if C and C.get('show') in dict(pool):
            m0, a = C['show'], dict(pool)[C['show']]
        others = [(m, r, k) for m, r, k in R if m != m0]
    e['ruled_as'] = m0
    e['ruled_kind'] = kind0
    e['rulings'] = [m for m, _, _ in R]
    if kind0 == 'final':
        e['final'] = a['ruling']
        e['final_reason'] = a.get('reason', '')
    else:
        e['third'] = a['ruling']
        e['third_reason'] = a.get('reason', '')
    if a['ruling'] == 'DOES_NOT_STAND':
        if kind0 == 'final':
            e['status'] = 'REFUTED'
        # (a third reading that does not stand agrees with the second reader's refutation; anything else was a
        # disagreement and returned above)
    else:
        e['status'] = 'CONFIRMED' if a['ruling'] == 'STANDS' else 'PARTLY'
        if m0 != g['id']:
            # the ruling was written against another report of the same difference: show that report's two sides,
            # so that "reading A" and "reading B" mean what the ruling meant
            q = recs[m0]
            e['sides_of'] = m0
            for k in ('a', 'b'):
                e[k] = q[k]
            e['others'] = q.get('others') or []
            e['kind'] = q.get('kind', e['kind'])
            e['depends'] = q.get('depends', e['depends'])
        for k in ('class', 'matter', 'recommend', 'basis', 'correction', 'plain', 'impact') + (('default_in_force',) if kind0 == 'final' else ()):
            if a.get(k):
                e[k] = a[k]
        if kind0 == 'final':
            e['needs_owner'] = bool(a.get('needs_owner')) and not e.get('owner_ruled')
            e['owner_question'] = a.get('owner_question', '') if e['needs_owner'] else ''
            e['owner_kind'] = (a.get('owner_kind') or '') if e['needs_owner'] else ''
        if a.get('title'):
            e['title'] = a['title']
    if not others and len(g['members']) == 1:
        return e
    if rec_rulings:
        return e
    unseen_reports, unseen_rulings = co.unseen_by(g, m0, kind0, adj, thr)
    unseen = set(unseen_rulings)
    ruled = {m for m, _, _ in R}
    also, unchecked = [], []
    a_dns = a['ruling'] == 'DOES_NOT_STAND'
    for m, r, k in others:
        if (m, k) not in unseen:
            continue                 # the ruling shown was written in sight of this one
        dns = r['ruling'] == 'DOES_NOT_STAND'
        if dns and recs[m].get('status') == 'REFUTED':
            continue                 # a refuted report whose refutation was confirmed: nothing to add
        c = (r.get('correction') or '').strip()
        label = 'ALSO, from the %s on the same difference as reported in %s: %s' % ('ruling' if k == 'final' else 'third reading', m, c)
        if C is not None:
            if not dns and not a_dns and c and m in (C.get('also') or []) and c not in e['correction']:
                also.append(label)
            continue
        unchecked.append('%s:%s' % (k, m))
        if a_dns or dns:
            if not (a_dns and dns):
                e['flags'] = e['flags'] + ['rulings_disagree: %s does not stand per the %s on %s' % (
                    g['id'], 'ruling' if (k if dns else kind0) == 'final' else 'third reading', m if dns else m0)]
            continue
        if k == 'final' and kind0 == 'final' and bool(r.get('needs_owner')) != bool(a.get('needs_owner')):
            e['flags'] = e['flags'] + ['rulings_disagree: owner decision per %s, not per %s' % (
                m0 if a.get('needs_owner') else m, m if a.get('needs_owner') else m0)]
        fa = side_file(recs[m0], a.get('recommend'))
        fr = side_file(recs[m], r.get('recommend'))
        if fa and fr and fa != fr:
            e['flags'] = e['flags'] + ['rulings_disagree: %s recommends %s, %s recommends %s' % (m0, fa, m, fr)]
        if r.get('class') and a.get('class') and r['class'] != a['class']:
            e['flags'] = e['flags'] + ['rulings_disagree: %s classes it %s, %s classes it %s' % (m0, a['class'], m, r['class'])]
        if c and c not in e['correction']:
            also.append(label)
    if C is None:
        lone = [m for m in unseen_reports if m not in ruled and recs[m].get('status') != 'REFUTED']
        if lone:
            e['flags'] = e['flags'] + ['unseen_report: the ruling shown (on %s) was written without sight of %s' % (m0, ', '.join(lone))]
            unchecked += ['report:' + m for m in lone]
    if unchecked:
        e['unchecked'] = unchecked
    if C is not None:
        e['compared'] = True
    if also and not a_dns:
        e['correction'] = e['correction'].rstrip() + ' — ' + ' — '.join(also)
    return e


def side_file(rec, recommend):
    """The file whose reading a recommendation keeps ('' when neither or both)."""
    if recommend == 'A':
        return rec['a'].get('file', '')
    if recommend == 'B':
        return rec['b'].get('file', '')
    return ''


_SPEC_FILES = None


def spec_files():
    """Paths of the specification files, relative to its root (never focus-app, never generated DDL)."""
    global _SPEC_FILES
    if _SPEC_FILES is None:
        root = sc.SPEC
        out = set()
        for base in ('prompts', 'docs', 'schema', 'sql', 'fixtures', 'tools', '.github'):
            for d, _, files in os.walk(os.path.join(root, base)):
                for f in files:
                    rel = os.path.relpath(os.path.join(d, f), root).replace(os.sep, '/')
                    if not rel.startswith('sql/ddl/'):
                        out.add(rel)
        for f in ('AGENTS.md', 'CLAUDE.md', 'README.md'):
            out.add(f)
        _SPEC_FILES = out
    return _SPEC_FILES


def files_named(text, known):
    """(file, first line number mentioned right after it or 0) for every specification file a correction names."""
    out = {}
    for m in re.finditer(r'(?<![\w/.-])((?:prompts|docs|schema|sql|fixtures|tools|\.github)/[\w./-]+|AGENTS\.md|CLAUDE\.md|README\.md)', text or ''):
        f = m.group(1).rstrip('.,;:')
        if f not in known:
            mm = re.fullmatch(r'prompts/(\d\d)', f)
            cand = [k for k in known if mm and k.startswith('prompts/%s_' % mm.group(1))]
            if len(cand) != 1:
                continue
            f = cand[0]
        tail = text[m.end():m.end() + 40]
        ln = re.match(r'[\s`*:,(]*(?:lines?|L|l\.)?\s*(\d{1,5})', tail) \
            or re.search(r'(?:\blines?\s+|\bl\.\s*|\bL)(\d{1,5})', tail)
        n = int(ln.group(1)) if ln else 0
        if f not in out or (n and not out[f]):
            out[f] = n
    return sorted(out.items())


def rec_text(e):
    r = e.get('recommend')
    if r == 'A':
        return 'reading A (%s)' % e['a'].get('file')
    if r == 'B':
        return 'reading B (%s)' % e['b'].get('file')
    if r == 'BOTH_COMPATIBLE':
        return 'both readings can stand together once the wording is aligned'
    return 'neither as written'


def owner_rec_text(e):
    """The recommended reading in the table of owner questions. A question has its own options (a), (b); the letter of
    a side of the report is left out there, so that the two are not mistaken for one another."""
    r = e.get('recommend')
    if r in ('A', 'B'):
        return 'as written in %s' % e['a' if r == 'A' else 'b'].get('file')
    return rec_text(e)


def loser_sides(e):
    r = e.get('recommend')
    if r == 'A':
        return [e['b']]
    if r == 'B':
        return [e['a']]
    return [e['a'], e['b']]


def entry_md(e, up, quote_limit=420, heading='###'):
    L = []
    tag = []
    if e.get('owner_ruled'):
        tag.append('**ruled by the owner**')
    if e['needs_owner']:
        tag.append('**owner decision**')
    tag.append('%s — %s' % (e['class'].lower(), MATTER_TEXT.get(e['matter'], e['matter'])))
    if e['status'] == 'UNJUDGED':
        tag.append('**not yet checked by a second reader**')
    elif e['status'] == 'PARTLY':
        tag.append('confirmed in part')
    if e.get('final'):
        tag.append('final judgment: %s' % {'STANDS': 'stands', 'PARTLY': 'stands in part', 'DOES_NOT_STAND': 'does not stand'}[e['final']])
    elif e.get('third'):
        tag.append('third reading: %s' % {'STANDS': 'stands', 'PARTLY': 'stands in part', 'DOES_NOT_STAND': 'does not stand'}[e['third']])
    L.append('%s %s — %s' % (heading, e['id'], txt(e['title'])))
    L.append('')
    L.append('*' + '; '.join(tag) + ('; ' + KIND_TEXT.get(e['kind'], '') if e['kind'] != 'CONTRADICTION' else '') + '*')
    L.append('')
    if e.get('plain'):
        L.append(txt(e['plain']))
        L.append('')
    L.append('- **A** %s: %s' % (ref(e['a'], up), side_text(e['a'], quote_limit)))
    L.append('- **B** %s: %s' % (ref(e['b'], up), side_text(e['b'], quote_limit)))
    for s in e['others'][:6]:
        L.append('  - also (%s) %s%s' % (txt(s.get('agrees', s.get('agrees_with', '?'))), ref(s, up),
                                         (': ' + code(s['quote'], 200)) if (s.get('quote') or '').strip() else ''))
    if e.get('depends'):
        L.append('- **What depends on it:** ' + txt(e['depends']))
    if e.get('recomputed'):
        L.append('- **Recomputed:** ' + txt(e['recomputed']))
    if e.get('impact'):
        L.append('- **If the wrong side is built:** ' + txt(e['impact']))
    L.append('- **Recommended reading:** %s. %s' % (rec_text(e), txt(e.get('basis', ''))))
    if e.get('owner_ruled'):
        L.append('- **Ruled:** ' + txt(e['owner_ruled']))
    if e['needs_owner'] and e.get('owner_question'):
        L.append('- **Question for the owner:** ' + txt(e['owner_question']))
    if e.get('default_in_force'):
        L.append('- **Until decided, the build would:** ' + txt(e['default_in_force']))
    if e.get('correction'):
        L.append('- **Smallest correction:** ' + txt(e['correction']))
    if e.get('reason'):
        L.append('- **Second reader:** ' + txt(e['reason']))
    if e.get('final_reason'):
        L.append('- **Final judgment:** ' + txt(e['final_reason']))
    elif e.get('third_reason'):
        L.append('- **Third reader:** ' + txt(e['third_reason']))
    for t in e.get('together') or []:
        L.append('- **Apply together with %s:** %s%s%s' % (
            ', '.join(t['with']), ('`%s`%s — ' % (t['file'], (' lines %s' % t['lines']) if t.get('lines') else '')) if t.get('file') else '',
            txt(t.get('what', '')), (' Combined edit: ' + txt(t['combined'])) if t.get('combined') else ''))
    for t in e.get('apply_notes') or []:
        L.append('- **Note for whoever applies this correction%s:** %s *(Raised by %s after the last check; looked up in the files by the orchestrator, not read by a further reader.)*' % (
            (' (with %s)' % ', '.join(i for i in t['ids'] if i != e['id'])) if len(t['ids']) > 1 else '', txt(t['note']), txt(t['from'] or 'a judge')))
    if e.get('reconciled'):
        L.append('- This ruling was written after the rulings on %s were compared with one another; it replaces the earlier ruling(s) on this difference (all are kept in `out/adjudications.jsonl` and `out/third_readings.jsonl`).' % ', '.join(e['reconciled']))
    extra = []
    if len(e['members']) > 1:
        extra.append('reported %d times (%s)' % (len(e['members']), ', '.join(e['members'])))
    if e.get('related'):
        extra.append('related: ' + ', '.join(e['related']))
    if extra:
        L.append('- ' + '; '.join(extra))
    L.append('')
    return '\n'.join(L)


def checked_text(e):
    if e.get('final'):
        return 'final judgment, reconciled' if e.get('reconciled') else 'final judgment'
    if e.get('third'):
        return 'third reading'
    if e['status'] == 'UNJUDGED':
        return 'first reader only'
    return 'second reader'


def row_md(e, up, where):
    return '| [%s](%s) | %s | %s | %s | %s | %s |' % (e['id'], where(e), esc(e['title'])[:220], ref(e['a'], up), ref(e['b'], up),
                                                     esc(rec_text(e)), checked_text(e))


ROW_HEAD = ['| id | difference | A | B | recommended | checked by |', '| --- | --- | --- | --- | --- | --- |']


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text if text.endswith('\n') else text + '\n')


def anchor(e):
    return e['id'].lower()


def stage_of(e):
    """The stage whose prompt states the gate or test (for the cannot-pass list)."""
    for s in (e['a'], e['b']):
        m = re.match(r'prompts/(\d\d)_', s.get('file', ''))
        if m:
            return m.group(1)
    return (e.get('stages') or ['—'])[0]


def main(dest):
    reg = co.cmd_merge(quiet=True)
    recs, units = reg['records'], reg['units']
    adj = co.adjudications()
    E = [effective(g, recs, adj) for g in reg['groups']]
    tog = together_sets({m: g['id'] for g in reg['groups'] for m in g['members']})
    for e in E:
        if e['id'] in tog and e['status'] != 'REFUTED':
            e['together'] = tog[e['id']]
    tier = {g['id']: co.tier_of(g) for g in reg['groups']}
    live = [e for e in E if e['status'] != 'REFUTED']
    notes_per, notes_all = apply_notes(live)
    for e in live:
        if e['id'] in notes_per:
            e['apply_notes'] = notes_per[e['id']]
    refuted = [e for e in E if e['status'] == 'REFUTED']
    sub = os.path.join(dest, 'spec_conflicts')
    unit_of = {e['id']: recs[e['id']]['unit'] for e in E}
    meta = {}
    try:
        meta = json.load(open(os.path.join(co.ROOT, 'report_meta.json'), encoding='utf-8'))
    except Exception:
        pass

    def where_main(e):
        return 'spec_conflicts/detail/%s.md#%s' % (unit_of[e['id']], anchor(e))

    def where_sub(e):
        return 'detail/%s.md#%s' % (unit_of[e['id']], anchor(e))

    def where_sub2(e):
        return '../detail/%s.md#%s' % (unit_of[e['id']], anchor(e))

    # ---- detail pages, one per unit
    by_unit = {}
    for e in E:
        by_unit.setdefault(unit_of[e['id']], []).append(e)
    up_detail = '../../../../../'
    for u, m in sorted(units.items()):
        es = sorted(by_unit.get(u, []), key=lambda e: e['id'])
        L = ['# %s — %s' % (u, unit_title(u, m)), '']
        L.append('Checked: %s. Findings recorded: %d (confirmed %d, confirmed in part %d, refuted %d, not yet second-read %d).' % (
            'read completely' if m.get('complete') else ('first reading not finished' if not m.get('swept') else 'read in part'),
            m['findings'], m['confirmed'], m['partly'], m['refuted'], m['unjudged']))
        if m.get('coverage'):
            L += ['', '**What was read:** ' + esc(m['coverage'])]
        if m.get('not_covered'):
            L += ['', '**Not covered:** ' + esc(m['not_covered'])]
        L.append('')
        folded = [r for r in recs.values() if r['unit'] == u and r['id'] not in {e['id'] for e in es}]
        for e in es:
            if e['status'] == 'REFUTED':
                continue
            L.append('<a id="%s"></a>' % anchor(e))
            L.append(entry_md(e, up_detail, heading='##'))
        if folded:
            gid = {mm: g['id'] for g in reg['groups'] for mm in g['members']}
            L += ['## Reports folded into another entry', '']
            for r in sorted(folded, key=lambda r: r['id']):
                L.append('- %s — %s → see [%s](%s.md#%s)' % (r['id'], esc(r['title'])[:200], gid[r['id']], unit_of[gid[r['id']]],
                                                             gid[r['id']].lower()))
            L.append('')
        ref_here = [e for e in es if e['status'] == 'REFUTED']
        if ref_here:
            L += ['## Did not stand (not counted)', '']
            for e in ref_here:
                L.append('- %s — %s. *Why it does not stand:* %s' % (e['id'], esc(e['title'])[:240], esc(e.get('final_reason') or e.get('reason', ''))))
            L.append('')
        write(os.path.join(sub, 'detail', u + '.md'), '\n'.join(L))

    # ---- corrections: one page per file that would change, and an index
    up_sub = '../../../../'
    corr = {}
    known = spec_files()
    for e in live:
        if not e.get('correction'):
            continue
        have = set()
        for s in loser_sides(e):
            corr.setdefault(s.get('file', '?'), []).append((first_line(s.get('lines')) or 0, e, s))
            have.add(s.get('file', '?'))
        # a correction often names further files (the same statement repeated elsewhere): list it there too
        for f, ln in files_named(e['correction'], known):
            if f not in have:
                have.add(f)
                corr.setdefault(f, []).append((ln, e, {'file': f, 'lines': str(ln) if ln else ''}))
    slug_of, used = {}, set()
    for f in sorted(corr):
        sl = re.sub(r'[^A-Za-z0-9_-]+', '_', f).strip('_') or 'file'
        while sl in used:
            sl += '_'
        used.add(sl)
        slug_of[f] = sl
    old = os.path.join(sub, 'corrections')
    if os.path.isdir(old):
        for fn in os.listdir(old):
            if fn.endswith('.md'):
                os.remove(os.path.join(old, fn))
    L = ['# Proposed corrections, by file', '',
         'One line per difference, listed under the file that would change (the side that is *not* the recommended reading;',
         'both files when neither side stands as written). Nothing here has been applied: no specification file is edited by',
         'the build (decision A-07, point 6). Entries marked **owner** wait for a decision. Where two or more entries edit',
         'the same lines of a file, the row says "one edit with ..." and the entry gives the combined text.', '',
         '| file that would change | corrections | of which wait for the owner |', '| --- | ---: | ---: |']
    for f in sorted(corr, key=lambda f: (-len({x[1]['id'] for x in corr[f]}), f)):
        rows = sorted(corr[f], key=lambda x: (x[0], x[1]['id']))
        seen, body = set(), []
        for ln, e, s in rows:
            if e['id'] in seen:
                continue
            seen.add(e['id'])
            tg = []
            for t in e.get('together') or []:
                tf = str(t.get('file') or '')
                if not tf or f in tf or tf in f or os.path.basename(f) in tf:
                    tg += [j for j in t['with'] if j not in tg]
            body.append('| %s | [%s](%s)%s%s | %s | %s |' % (s.get('lines') or '—', e['id'], where_sub2(e),
                                                            ' **owner**' if e['needs_owner'] else '',
                                                            (' — one edit with %s (see the entry)' % ', '.join(sorted(tg))) if tg else '',
                                                            checked_text(e), esc(e['correction'])))
        n_own = len({x[1]['id'] for x in corr[f] if x[1]['needs_owner']})
        L.append('| [`%s`](corrections/%s.md) | %d | %d |' % (f, slug_of[f], len(seen), n_own))
        P = ['# Corrections proposed for `%s` (%d)' % (f, len(seen)), '',
             'In line order. Part of the register in [`../../SPEC_CONFLICTS.md`](../../SPEC_CONFLICTS.md); the file itself: '
             '[`%s`](%s%s). Nothing has been applied.' % (f, up_detail, f), '',
             '| line | id | checked by | correction |', '| ---: | --- | --- | --- |'] + body
        write(os.path.join(sub, 'corrections', slug_of[f] + '.md'), '\n'.join(P))
    L.append('')
    if notes_all:
        by_id = {e['id']: e for e in live}
        L += ['## Notes on correction texts, raised after the last check (%d)' % len(notes_all), '',
              'The last judges and checkers remarked on these correction texts when no further round of checking followed.',
              'The orchestrator looked each one up in the files; none was read by a further reader. Each note is repeated in',
              'the entries it names.', '',
              '| entries | note | raised by |', '| --- | --- | --- |']
        for it in notes_all:
            L.append('| %s | %s | %s |' % (', '.join('[%s](%s)' % (i, where_sub(by_id[i])) for i in it['ids']), esc(it['note']), esc(it['from'])))
        L.append('')
    write(os.path.join(sub, 'CORRECTIONS.md'), '\n'.join(L))

    # ---- refuted
    L = ['# Reports that did not stand', '',
         'Reported by a first reader and refuted by the second reader (or by the final judgment). They are not counted in',
         'the register; they are kept so that nobody reports them again.', '',
         '| id | report | why it does not stand |', '| --- | --- | --- |']
    for e in sorted(refuted, key=lambda e: unit_sort(e['id'])):
        L.append('| %s | %s (%s vs %s) | %s |' % (e['id'], esc(e['title'])[:260], ref(e['a'], up_sub), ref(e['b'], up_sub),
                                                 esc(e.get('final_reason') or e.get('reason', ''))))
    write(os.path.join(sub, 'REFUTED.md'), '\n'.join(L))

    # ---- machine-readable
    with open(os.path.join(sub, 'register.json'), 'w', encoding='utf-8') as f:
        f.write(scrub(json.dumps({'units': units, 'differences': [e for e in E if e['status'] != 'REFUTED']},
                                 ensure_ascii=False, indent=1, sort_keys=True)) + '\n')

    # ---- folder guide
    write(os.path.join(sub, 'README.md'), readme_text())

    # ---- the lists
    up = '../../../'
    owner = sorted([e for e in live if e['needs_owner']], key=lambda e: (MATTER_ORDER.index(e['matter']), unit_sort(e['id'])))
    beh = [e for e in live if e['class'] == 'BEHAVIOR' and not e['needs_owner']]
    edi = [e for e in live if e['class'] != 'BEHAVIOR' and not e['needs_owner']]
    cannot = [e for e in live if e['kind'] == 'CANNOT_PASS']
    unj = [e for e in live if e['status'] == 'UNJUDGED']
    n_reports = len(recs)

    P = ['# Decisions needed from the owner (%d)' % len(owner), '',
         'Part of the register in [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md) (section 2). Each entry gives both readings by file',
         'and line, what depends on the choice, the recommended reading and what the build would do until the decision is made',
         '(the reading that withholds rather than guesses).', '']
    for kind, ktitle, kintro in OWNER_KINDS:
        ksel = [e for e in owner if (e.get('owner_kind') or '') == kind]
        if not ksel:
            continue
        P += ['## %s (%d)' % (ktitle, len(ksel)), '', kintro, '']
        for mt in MATTER_ORDER:
            sel = [e for e in ksel if e['matter'] == mt]
            if not sel:
                continue
            P += ['### %s (%d)' % (MATTER_TEXT[mt][0].upper() + MATTER_TEXT[mt][1:], len(sel)), '']
            for e in sel:
                P.append('<a id="%s"></a>' % anchor(e))
                P.append(entry_md(e, up_sub, quote_limit=420, heading='####'))
    # questions a reader or an earlier ruling wanted to put to the owner, which the ruling now in force settles from the
    # specification: listed, so that the owner can overrule any of them
    asked = set()
    for store in ('adjudications.jsonl', 'third_readings.jsonl'):
        for v in sc.jl_read(os.path.join(co.OUT, store)):
            if v.get('needs_owner') and v.get('ruling') != 'DOES_NOT_STAND':
                asked.add(v.get('id'))
    settled = []
    for e in live:
        if e['needs_owner']:
            continue
        was = [m for m in e['members'] if (recs[m].get('needs_owner') and recs[m].get('status') != 'REFUTED') or m in asked]
        if was:
            settled.append((e, was))
    if settled:
        P += ['## Questions that were raised for the owner and settled from the specification (%d)' % len(settled), '',
              'A reader or an earlier ruling wanted to put each of these to the owner. The ruling now in force found that a dated',
              'owner decision or a text of higher authority already answers it, and recommends that answer without asking again.',
              'They are listed here so that the owner can overrule any of them; the reasoning is behind the id.', '',
              '| id | affects | difference | recommended | settled by |', '| --- | --- | --- | --- | --- |']
        for e, was in sorted(settled, key=lambda x: (MATTER_ORDER.index(x[0]['matter']), x[0]['id'])):
            P.append('| [%s](%s) | %s | %s | %s | %s |' % (e['id'], where_sub(e), MATTER_SHORT[e['matter']], esc(e['title'])[:220],
                                                         esc(owner_rec_text(e)), esc(str(e.get('basis', ''))[:420])))
        P.append('')
    att = attention_rows(live, where_sub)
    if att:
        P += ['## Settled without a question, but shown to the owner (%d)' % len(att), ''] + ATTENTION_INTRO + att + ['']
    write(os.path.join(sub, 'OWNER_DECISIONS.md'), '\n'.join(P))

    for mt in MATTER_ORDER:
        sel = sorted([e for e in beh if e['matter'] == mt], key=lambda e: unit_sort(e['id']))
        P = ['# Differences that change the build — %s (%d)' % (MATTER_TEXT[mt], len(sel)), '',
             'Part of the register in [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md) (section 3). The recommended reading follows the',
             'specification\'s own order of authority. Full text of each entry (quotes, what depends on it, the reasoning, the',
             'correction) is behind the id. Differences that wait for the owner are in [`OWNER_DECISIONS.md`](OWNER_DECISIONS.md).', ''] + ROW_HEAD
        for e in sel:
            P.append(row_md(e, up_sub, where_sub))
        write(os.path.join(sub, 'BEHAVIOR_%s.md' % mt), '\n'.join(P))

    P = ['# Gates and tests that cannot pass as written (%d)' % len(cannot), '',
         'Part of the register in [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md) (section 4). A stage whose gate cannot pass cannot be',
         'closed as its prompt is written; each entry names the smallest correction.', '',
         '| stage | id | what cannot pass | where | recommended | checked by |', '| --- | --- | --- | --- | --- | --- |']
    for e in sorted(cannot, key=lambda e: (stage_of(e), unit_sort(e['id']))):
        P.append('| %s | [%s](%s)%s | %s | %s | %s | %s |' % (stage_of(e), e['id'], where_sub(e), ' **owner**' if e['needs_owner'] else '',
                                                           esc(e['title'])[:300], ref(e['a'], up_sub), esc(rec_text(e)), checked_text(e)))
    write(os.path.join(sub, 'CANNOT_PASS.md'), '\n'.join(P))

    P = ['# Editorial differences (%d)' % len(edi), '',
         'Part of the register in [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md) (section 5). Names, counts, section numbers and',
         'references that disagree without changing what is built. Full text of each entry is behind the id.', ''] + ROW_HEAD
    for e in sorted(edi, key=lambda e: unit_sort(e['id'])):
        P.append(row_md(e, up_sub, where_sub))
    write(os.path.join(sub, 'EDITORIAL.md'), '\n'.join(P))

    # both sides are normative reference pages: the case the repository rule names ("report both and stop")
    def is_ref(side):
        return str(side.get('file', '')).startswith('docs/reference/')
    refref = sorted([e for e in live if is_ref(e['a']) and is_ref(e['b']) and not e['b'].get('absent')],
                    key=lambda e: (e['a'].get('file'), first_line(e['a'].get('lines')) or 0, unit_sort(e['id'])))
    P = ['# Differences between two reference pages (%d)' % len(refref), '',
         'Part of the register in [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md). The repository rule (`CLAUDE.md`): "Reference documents',
         'in `docs/reference/` are normative; when two disagree, report both (file and line) and stop." These are the entries of the',
         'register in which both sides are reference pages (a page disagreeing with itself included). The recommended reading names',
         'the page that owns the topic according to `docs/reference/00_INDEX.md`, or the side a dated owner decision, the schema, the',
         'installed SQL or a policy file supports; it is a proposal, not a decision.', '',
         '| id | affects | difference | A | B | recommended | checked by |', '| --- | --- | --- | --- | --- | --- | --- |']
    for e in refref:
        P.append('| [%s](%s)%s | %s | %s | %s | %s | %s | %s |' % (
            e['id'], where_sub(e), ' **owner**' if e['needs_owner'] else '',
            ('editorial' if e['class'] != 'BEHAVIOR' else MATTER_SHORT.get(e['matter'], e['matter'].lower())),
            esc(e['title'])[:220], ref(e['a'], up_sub), ref(e['b'], up_sub), esc(rec_text(e)), checked_text(e)))
    write(os.path.join(sub, 'REFERENCE_PAGES.md'), '\n'.join(P))

    # one flat list of everything, for sorting and filtering
    import csv
    with open(os.path.join(sub, 'all_differences.csv'), 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['id', 'checked_by', 'second_reading', 'final_judgment', 'needs_owner', 'class', 'affects', 'kind', 'difference',
                    'a_file', 'a_lines', 'b_file', 'b_lines', 'recommended', 'file_to_change', 'reported_as'])
        for e in sorted(live, key=lambda e: unit_sort(e['id'])):
            w.writerow([e['id'], checked_text(e), recs[e['id']]['status'], e.get('final') or '', 'yes' if e['needs_owner'] else 'no',
                        e['class'], e['matter'], e['kind'], re.sub(r'\s+', ' ', scrub(e['title'])), e['a'].get('file'),
                        e['a'].get('lines') or '', e['b'].get('file'), e['b'].get('lines') or '', e.get('recommend'),
                        '; '.join(sorted({x.get('file', '?') for x in loser_sides(e)})), ' '.join(e['members'])])

    disagree = [(e['id'], f) for e in E for f in e.get('flags', []) if str(f).startswith(('rulings_disagree', 'unseen_report'))]
    if disagree:
        print('REVIEW: %d folded difference(s) carry rulings that differ, or a report nobody ruled on:' % len({i for i, _ in disagree}))
        for i, f in disagree:
            print('   %s  %s' % (i, f))
    unch = [e for e in E if e.get('unchecked')]
    if unch:
        print('UNCHECKED: %d folded difference(s) whose rulings were written apart and have not been compared: %s' % (
            len(unch), ' '.join(e['id'] for e in unch[:400])))

    # ---- main page
    L = ['# Specification conflicts — the complete register', '']
    if meta.get('status_line'):
        L += [meta['status_line'], '']
    L += ['## 1. The result on one page', '']
    n_conf = sum(1 for e in live if e['status'] == 'CONFIRMED')
    n_part = sum(1 for e in live if e['status'] == 'PARTLY')
    n_final = sum(1 for e in live if e.get('final'))
    mat_live = [e for e in live if tier.get(e['id'], 0) in (1, 2, 3) or e['needs_owner']
                or (e['class'] == 'BEHAVIOR' and e['matter'] in co.MAT)]
    L.append('- **%d differences** are in the register: %d confirmed, %d confirmed in part%s. %d reports were filed in all; %d repeated '
             'a difference already reported; %d did not stand and are listed in [`spec_conflicts/REFUTED.md`](spec_conflicts/REFUTED.md).' % (
                 len(live), n_conf, n_part, (', **%d not yet read by a second reader**' % len(unj)) if unj else '',
                 n_reports, sum(len(e['members']) - 1 for e in E), len(refuted)))
    L.append('- **%d need the owner\'s decision** — nothing of higher authority in the specification settles them (section 2).' % len(owner))
    L.append('- **%d change what would be built** and are settled by the specification\'s own order of authority (section 3); '
             '**%d are editorial** — names, counts, references (section 5).' % (len(beh), len(edi)))
    L.append('- **%d gates or tests cannot pass as written** (section 4).' % len(cannot))
    L.append('- **%d are between two normative reference pages** — the case for which the repository rule says "report both (file and '
             'line) and stop": [`spec_conflicts/REFERENCE_PAGES.md`](spec_conflicts/REFERENCE_PAGES.md).' % len(refref))
    L.append('- Every difference was read twice: the reader who found it, and a second reader who tried to refute it. **%d differences '
             'were then judged a third time** by a final judge who had both earlier readings and re-opened the cited files%s.' % (
                 n_final, (' — %d of the %d that need the owner, were disputed between readers, or change a plan, a score, a dollar '
                           'figure, access or stored history' % (sum(1 for e in mat_live if e.get('final')), len(mat_live))) if mat_live else ''))
    n_third = sum(1 for e in E if e.get('third') and not e.get('final'))
    if n_third:
        t_live = [e for e in live if e.get('third') and not e.get('final')]
        L.append('- **%d more were read a third time** by a third reader working to the final judge\'s instructions: %d differences '
                 'that change only a name, path, code or count that other parts depend on, %d editorial ones, and %d findings the '
                 'second reader had refuted, which the third reader also found not to stand. Where the third reader disagreed '
                 'with the second, the difference went to the final judge and is counted above.' % (
                     n_third, sum(1 for e in t_live if e['class'] == 'BEHAVIOR'), sum(1 for e in t_live if e['class'] != 'BEHAVIOR'),
                     sum(1 for e in refuted if e.get('third') and not e.get('final'))))
    n_two = sum(1 for e in live if not e.get('final') and not e.get('third'))
    if n_two:
        L.append('- %d differences have been read twice only (no final judgment and no third reading).' % n_two)
    L.append('- Every quoted passage was checked by a program against the cited file and lines before it was accepted.')
    L.append('- Proposed corrections, by file and line: [`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md). '
             'Nothing has been changed in the specification.')
    L.append('')
    L += ['| What the difference affects | needs the owner | changes the build | editorial | total |', '| --- | ---: | ---: | ---: | ---: |']
    for mt in MATTER_ORDER:
        a = sum(1 for e in owner if e['matter'] == mt)
        b = sum(1 for e in beh if e['matter'] == mt)
        c = sum(1 for e in edi if e['matter'] == mt)
        if a + b + c:
            L.append('| %s | %d | %d | %d | %d |' % (MATTER_TEXT[mt], a, b, c, a + b + c))
    L.append('| **all** | **%d** | **%d** | **%d** | **%d** |' % (len(owner), len(beh), len(edi), len(live)))
    L.append('')
    files = {}
    for e in live:
        for s in loser_sides(e):
            files.setdefault(s.get('file', '?'), set()).add(e['id'])
    L += ['Files with the most proposed corrections (all files: [`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md)):', '',
          '| file | corrections |', '| --- | ---: |']
    for f, ids in sorted(files.items(), key=lambda x: (-len(x[1]), x[0]))[:15]:
        L.append('| %s | %d |' % (('[`%s`](spec_conflicts/corrections/%s.md)' % (f, slug_of[f])) if f in slug_of else '`%s`' % f, len(ids)))
    L.append('')
    if meta.get('preface'):
        L += [meta['preface'], '']

    L += ['## 2. Decisions needed from the owner (%d)' % len(owner), '']
    if not owner:
        L += ['None.', '']
    else:
        L += ['Each row is one question. Both readings with file and line, what depends on the choice and the reasoning are behind',
              'the id, in [`spec_conflicts/OWNER_DECISIONS.md`](spec_conflicts/OWNER_DECISIONS.md). Until a question is answered the build',
              'does what the last column says — the reading that withholds rather than guesses — and records it as a default,',
              'not as a decision.', '']
        k = 0
        for kind, ktitle, kintro in OWNER_KINDS:
            ksel = [e for e in owner if (e.get('owner_kind') or '') == kind]
            if not ksel:
                continue
            k += 1
            L += ['### 2.%d %s (%d)' % (k, ktitle, len(ksel)), '', kintro, '',
                  '| id | affects | question | recommended | until decided, the build would |', '| --- | --- | --- | --- | --- |']
            for e in ksel:
                L.append('| [%s](spec_conflicts/OWNER_DECISIONS.md#%s) | %s | %s | %s | %s |' % (
                    e['id'], anchor(e), MATTER_SHORT[e['matter']], esc(e.get('owner_question') or e['title']), esc(owner_rec_text(e)),
                    esc(e.get('default_in_force') or '—')))
            L.append('')
    att = attention_rows(live, lambda e: 'spec_conflicts/' + where_sub(e))
    if att:
        L += ['### Settled without a question, but shown to the owner (%d)' % len(att), ''] + ATTENTION_INTRO + att + ['']
    L += ['Questions that a reader or an earlier ruling wanted to put to the owner, and that the ruling now in force settles from',
          'the specification, are listed at the end of [`spec_conflicts/OWNER_DECISIONS.md`](spec_conflicts/OWNER_DECISIONS.md), so',
          'that the owner can overrule any of them.', '']

    L += ['## 3. Differences that change the build, settled by the order of authority (%d)' % len(beh), '',
          'The recommended reading follows the order: dated owner decisions; the schema; the SQL procedures and their tests;',
          'the policy bundles; the reference pages; the acceptance catalog; the stage prompts. One page per kind of effect:', '',
          '| what the difference affects | differences | with a final judgment | with a third reading | list |', '| --- | ---: | ---: | ---: | --- |']
    for mt in MATTER_ORDER:
        sel = [e for e in beh if e['matter'] == mt]
        if not sel:
            continue
        L.append('| %s | %d | %d | %d | [`spec_conflicts/BEHAVIOR_%s.md`](spec_conflicts/BEHAVIOR_%s.md) |' % (
            MATTER_TEXT[mt], len(sel), sum(1 for e in sel if e.get('final')),
            sum(1 for e in sel if e.get('third') and not e.get('final')), mt, mt))
    L.append('')
    if meta.get('behavior_note'):
        L += [meta['behavior_note'], '']

    L += ['## 4. Gates and tests that cannot pass as written (%d)' % len(cannot), '']
    if not cannot:
        L += ['None recorded.', '']
    else:
        L += ['A stage whose gate cannot pass cannot be closed as its prompt is written. The list with the correction for each:',
              '[`spec_conflicts/CANNOT_PASS.md`](spec_conflicts/CANNOT_PASS.md). By stage:', '',
              '| stage | cannot pass | entries |', '| --- | ---: | --- |']
        bs = {}
        for e in cannot:
            bs.setdefault(stage_of(e), []).append(e)
        for st in sorted(bs):
            L.append('| %s | %d | %s |' % (st, len(bs[st]), ', '.join('[%s](%s)' % (e['id'], where_main(e))
                                                                      for e in sorted(bs[st], key=lambda e: unit_sort(e['id'])))))
        L.append('')

    L += ['## 5. Editorial differences (%d)' % len(edi), '',
          'Names, counts, section numbers and references that disagree without changing what is built:',
          '[`spec_conflicts/EDITORIAL.md`](spec_conflicts/EDITORIAL.md).', '']

    L += ['## 6. What was checked', '']
    if meta.get('method'):
        L += [meta['method'], '']
    L += ['| unit | what | first reading | reports | stand | did not stand | not second-read | detail |',
          '| --- | --- | --- | ---: | ---: | ---: | ---: | --- |']
    for u, m in sorted(units.items(), key=lambda x: unit_sort(x[0])):
        L.append('| %s | %s | %s | %d | %d | %d | %d | [detail](spec_conflicts/detail/%s.md) |' % (
            u, esc(unit_title(u, m))[:110],
            'complete' if m.get('complete') else ('not finished' if not m.get('swept') else 'in part'),
            m['findings'], m['confirmed'] + m['partly'], m['refuted'], m['unjudged'], u))
    L.append('')
    if meta.get('limits'):
        L += ['### Limits of this register', '', meta['limits'], '']
    if meta.get('rerun'):
        L += ['## 7. How to re-run', '', meta['rerun'], '']
    write(os.path.join(dest, 'SPEC_CONFLICTS.md'), '\n'.join(L))
    print('rendered: %d differences stand (%d owner, %d behavior, %d editorial), %d did not stand, %d with a final judgment, %d with a third reading, %d units -> %s' % (
        len(live), len(owner), len(beh), len(edi), len(refuted), n_final, n_third, len(units), dest))
    waiting = [(e['id'], f) for e in E for f in e.get('flags', []) if str(f).startswith('third_reader_disagrees')]
    if waiting:
        print('WAITING: %d group(s) where the third reader disagrees and no final ruling exists yet' % len(waiting))
    return 0


README = """# spec_conflicts — the register's detail, data and tools

The register itself is [`../SPEC_CONFLICTS.md`](../SPEC_CONFLICTS.md). This folder holds everything behind it.

| Path | What it is |
| --- | --- |
| [`OWNER_DECISIONS.md`](OWNER_DECISIONS.md) | every difference that waits for the owner, in full |
| `BEHAVIOR_PLAN.md`, `BEHAVIOR_SCORE.md`, `BEHAVIOR_MONEY.md`, `BEHAVIOR_ACCESS.md`, `BEHAVIOR_HISTORY.md`, `BEHAVIOR_INTERFACE.md`, `BEHAVIOR_NONE.md` | the differences that change the build, one page per kind of effect |
| [`CANNOT_PASS.md`](CANNOT_PASS.md) | gates and tests that cannot pass as written, by stage |
| [`REFERENCE_PAGES.md`](REFERENCE_PAGES.md) | the differences in which both sides are normative reference pages |
| [`EDITORIAL.md`](EDITORIAL.md) | names, counts and references that disagree without changing the build |
| [`CORRECTIONS.md`](CORRECTIONS.md), `corrections/<file>.md` | every proposed correction: an index, and one page per file that would change, in line order |
| [`REFUTED.md`](REFUTED.md) | reports that did not stand, with the reason |
| [`all_differences.csv`](all_differences.csv) | one row per difference (sortable, filterable) |
| `register.json` | the same, machine-readable, with quotes. The fields `depends`, `recomputed` and `safer` are the first reader's words, kept as reported; what is in force is in `recommend`, `basis`, `correction`, `needs_owner` and the reason fields |
| `detail/<unit>.md` | every difference in full, grouped by the check that reported it |
| `units/<unit>/` | the ledger as written by the readers: `findings.jsonl` (as recorded), `verdicts.jsonl` (second reading), `DONE.json` and `VERIFIED*.json` (what was covered), `progress.md`, and for the censuses `candidates.tsv` (the mismatches the script reported) |
| `out/adjudications.jsonl` | the final rulings (one JSON object per line; the last line for an id is the one in force; a ruling's "A" and "B" are the two sides of the report whose id it carries) |
| `out/third_readings.jsonl` | the third readings, in the same format |
| `out/merges.jsonl` | reports that a final judge or a third reader ruled to be one and the same difference, folded together (each fold was compared again in the consistency pass) |
| `out/splits.jsonl` | reports that a final judge ruled to be a different difference from the reports whose passages they share, kept apart; with `hard`, reports a checker found to be a different difference after they had been folded, taken out again |
| `out/seen.json` | for every ruling in force: the packet it was written from and the reports and third readings of its group that the packet showed (so that rulings written apart can be told from rulings written in sight of each other) |
| `out/consistency/` | the consistency pass. Checkers' answers: `groupsv_*.json` (folded differences whose rulings were written apart), `lettersv_*.json` (recommended side against the entry's own basis and correction), `requests_*.json` and `clustersv_*.json` (what judges asked to be kept in agreement, and whether it is), `detect_*.json` (corrections that collide in one file). Collected from them: `compatible.json` (folded differences where one ruling stands for all, and which further corrections are kept), `splits_proposed.json`, `to_reconcile.json` (sent to a reconciling judge), `together.json` (edits of the same lines to apply as one), `duplicates.json` (entries a checker found to be one difference recorded under two ids). The check ran in three rounds. `round1/` and `round2/` hold the first round and the second, confirming round as they were (answers, inputs and lists; `escalated_r1.json` and `escalated_r2.json` are the cases a bound reconciler sent on to a final judge; `round2/requests_r2.json` the first-round cases and sets that the second round checked again). The files at this level are those of the third, closing check, which read only what had changed since the second round: `changed.json` (the differences ruled on again or recorded since the second round's render), `requests_r3.json` (the second-round cases and sets that touch them), `requests_new.json` (entries recorded after the per-file check, against the entries that edit the same or neighbouring lines), `requests_2*.json` (what the judges of the second reconciliation asked for in their notes), `carried.json` (sets whose differences were not ruled on again, kept as they were); no per-file check was run in the closing check. `applynotes_*.json`: every remark the last judges made about a correction text, checked against the present entries and the files; those that hold are printed in the entries and listed at the end of `CORRECTIONS.md`. Files named `*_m<n>.json` were written by the orchestrator from a judge's or checker's remark, not by a checker |
| `out/reader_notes.txt` | the closing notes of every reader and judge, as returned |
| `units/SJ/notes_*`, `units/SK/notes_*`, `units/SL/notes_*` (`…_mentions.md`, `…_result.md`) | the three completeness passes: every difference a reader or judge mentioned without recording it, and what became of it |
| [`METHOD_READER_INSTRUCTIONS.md`](METHOD_READER_INSTRUCTIONS.md) | the instructions each kind of reader received, word for word |
| `legacy/WB_raw.json` | the free-text result of the first cross-check of the reference pages (2026-12-04), re-established in the ledger as unit `WB` |
| `units.json` | what each unit was asked to check |
| `tools/sc.py` | the ledger tool; it accepts a finding only if both quotes stand at the cited lines |
| `tools/consolidate.py`, `tools/render.py` | merge the ledgers, fold repeated reports, select what gets a final ruling or a third reading, render the pages |
| `tools/checksaved.py` | check that every ruling a judge wrote is stored, under the report it was written on (needs the judges' work folders, which are not kept here) |
| `tools/notes.py`, `tools/meta.py` | collect the readers' closing notes for the completeness passes; compute the counts quoted on the main page |
| `tools/consist.py` | the inputs of the consistency checkers and the collection of their answers |
| `tools/census/*.py` | re-runnable censuses of one kind of name or number across every specification file |

Unit ids: `P00`…`P31` a stage prompt checked against everything it names; `X-…` a census (settings, policy keys, CLI
commands, reason codes, API operations, acceptance ids, decision ids, numbers, module names, test names, fixtures);
`R…` a reference page; `Q…` hand-written SQL and its tests; `Y…` schema YAML; `T01` the repository's own tools, CI
workflow and data files; `WB` the first cross-check of the reference pages (2026-12-04); `SC` the two conflicts recorded
before the full check began; `SA` two differences met while the owner's economics addendum was answered; `SJ`, `SK` and
`SL` differences that readers and judges mentioned in their notes without recording them (the three completeness passes);
`X-FIX2`, `X-API2` and `X-ACC2` the parts that the censuses `X-FIX`, `X-API` and `X-ACC` reported as not reached. A
difference keeps the id of the first report that found it; later reports of the same difference are listed with it.

## Using the tools

All tools are standard-library Python and find the specification root from their own location (or `SC_SPEC`).

```bash
python3 tools/sc.py status            # every unit: reports, second readings, refuted
python3 tools/sc.py recheck           # after the specification is edited: which recorded quotes no longer stand
python3 tools/census/X-SET.py         # rebuild one census (writes units/X-SET/occurrences.tsv and candidates.tsv)
python3 tools/consolidate.py merge    # counts by class and by what the difference affects
python3 tools/consolidate.py render ..   # re-render ../SPEC_CONFLICTS.md and this folder from the ledger
```

`recheck` is the way to follow a correction pass: an entry whose quoted passage is no longer in its file has been
changed (corrected or moved) and can be closed or re-read.
"""


def readme_text():
    """The README of the detail folder, with the completeness units named from report_facts.json."""
    try:
        F = json.load(open(os.path.join(co.ROOT, 'report_facts.json'), encoding='utf-8'))
    except Exception:
        F = {}
    cps = F.get('completeness') or []
    us = [c['unit'] for c in cps] or ['SJ', 'SK', 'SL']
    words = {1: 'one', 2: 'two', 3: 'three', 4: 'four', 5: 'five', 6: 'six', 7: 'seven', 8: 'eight', 9: 'nine'}
    n = words.get(len(us), str(len(us)))
    files = ', '.join('`units/%s/notes_*`' % u for u in us)
    full = [c['unit'] for c in cps if c.get('added')] or us
    names = ', '.join('`%s`' % u for u in full[:-1]) + (' and ' if len(full) > 1 else '') + '`%s`' % full[-1]
    empty = [c['unit'] for c in cps if not c.get('added')]
    t = README
    for old, new in (('`units/SJ/notes_*`, `units/SK/notes_*`, `units/SL/notes_*`', files),
                     ('the three completeness passes', 'the %s completeness passes' % n),
                     ('`SJ`, `SK` and\n`SL` differences', names + ' differences')):
        assert old in t, old
        t = t.replace(old, new)
    if empty:
        old = 'without recording them (the %s completeness passes);' % n
        assert old in t, old
        t = t.replace(old, 'without recording them (the %s completeness passes; %s found none, so %s);' % (
            n, 'the last one' if len(empty) == 1 else 'the last %d' % len(empty),
            ' and '.join('unit `%s` is empty' % u for u in empty)))
    return t


def unit_title(u, m):
    if m.get('title'):
        return m['title']
    mm = re.fullmatch(r'P(\d\d)', u)
    if mm:
        d = os.path.join(sc.SPEC, 'prompts')
        for f in sorted(os.listdir(d)):
            if f.startswith(mm.group(1) + '_'):
                return 'stage prompt `prompts/%s`' % f
    return u


def unit_sort(u):
    order = {'S': 0, 'P': 1, 'X': 2, 'W': 3, 'R': 4, 'Q': 5, 'Y': 6}
    return (order.get(u[0], 9), u)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
