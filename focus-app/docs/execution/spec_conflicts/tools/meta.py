#!/usr/bin/env python3
"""Write report_meta.json: the texts of the register's main page that quote measured counts.

    python3 meta.py            the texts for the finished register
    python3 meta.py --draft    the same with a status line that says the check is still running

Every count is computed from the ledger at the moment this runs. Counts the ledger does not hold (how many notes the
completeness passes read, what the consistency pass found) are read from report_facts.json next to units.json.
Standard library only."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sc  # noqa: E402
import consolidate as co  # noqa: E402
import render  # noqa: E402

ROOT = os.path.dirname(HERE)


def pct(a, b):
    return '%d%%' % round(100.0 * a / b) if b else 'n/a'


def facts():
    return render.facts()


def unit_kinds(units):
    k = {}
    for u in units:
        if re.fullmatch(r'P\d\d', u):
            n = 'P'
        elif re.fullmatch(r'X-(FIX2|API2|ACC2)', u):
            n = 'GAP'
        elif u.startswith('X-'):
            n = 'X'
        elif u.startswith('R'):
            n = 'R'
        elif u.startswith('Q'):
            n = 'Q'
        elif u.startswith('Y'):
            n = 'Y'
        else:
            n = u
        k[n] = k.get(n, 0) + 1
    return k


def third_stats(reg, adj, thr):
    """Third readings: how many groups, how the third reader ruled, where it disagreed with the second reader and what
    the final judge then decided."""
    recs = reg['records']
    out = {'groups': 0, 'stands': 0, 'partly': 0, 'does_not_stand': 0, 'disagree': 0, 'disagree_ruled': 0,
           'final_with_third': 0, 'final_with_second': 0, 'final_other': 0, 'reasons': {}}
    for g in reg['groups']:
        m, t = co.third_of(g, thr)
        if not t:
            continue
        out['groups'] += 1
        out[{'STANDS': 'stands', 'PARTLY': 'partly', 'DOES_NOT_STAND': 'does_not_stand'}[t['ruling']]] += 1
        why = co.third_disagrees(g, recs, thr)
        if not why:
            continue
        out['disagree'] += 1
        key = re.sub(r' (PLAN|SCORE|MONEY|ACCESS|HISTORY)$', ' a plan, a score, money, access or history', why)
        key = re.sub(r'classes it \w+, the second reader \w+', 'classes it differently', key)
        out['reasons'][key] = out['reasons'].get(key, 0) + 1
        fin = [adj[x] for x in g['members'] if x in adj]
        if not fin:
            continue
        out['disagree_ruled'] += 1
        a = fin[-1]
        second_stood = g['status'] != 'REFUTED'
        third_stood = t['ruling'] != 'DOES_NOT_STAND'
        final_stood = a['ruling'] != 'DOES_NOT_STAND'
        if second_stood != third_stood:
            out['final_with_third' if final_stood == third_stood else 'final_with_second'] += 1
        else:
            # both say it stands; they differ on class, side or owner: compare the class and the owner flag
            same_t = (a.get('class') == t.get('class')) and (bool(a.get('needs_owner')) == bool(t.get('needs_owner')))
            same_s = (a.get('class') == g.get('class')) and (bool(a.get('needs_owner')) == bool(g.get('needs_owner')))
            if same_t and not same_s:
                out['final_with_third'] += 1
            elif same_s and not same_t:
                out['final_with_second'] += 1
            else:
                out['final_other'] += 1
    return out


def main(argv):
    draft = '--draft' in argv
    F = facts()
    reg = co.cmd_merge(quiet=True)
    recs = reg['records']
    units = reg['units']
    adj = co.adjudications()
    thr = co.third_readings()
    E = [render.effective(g, recs, adj, thr) for g in reg['groups']]
    live = [e for e in E if e['status'] != 'REFUTED']
    refuted = [e for e in E if e['status'] == 'REFUTED']
    owner = [e for e in live if e['needs_owner']]
    n_final = sum(1 for e in E if e.get('final'))
    n_final_live = sum(1 for e in live if e.get('final'))
    n_third = sum(1 for e in E if e.get('third') and not e.get('final'))
    n_two = sum(1 for e in E if not e.get('final') and not e.get('third'))
    n_two_live = sum(1 for e in live if not e.get('final') and not e.get('third'))
    n_reports = len(recs)
    st = {'CONFIRMED': 0, 'PARTLY': 0, 'REFUTED': 0, 'UNJUDGED': 0}
    for r in recs.values():
        st[r['status']] = st.get(r['status'], 0) + 1
    added2 = sum(1 for r in recs.values() if re.search(r'-V\d+$', r['id']))
    merges = len(sc.jl_read(os.path.join(co.OUT, 'merges.jsonl')))
    splits = len(sc.jl_read(os.path.join(co.OUT, 'splits.jsonl')))
    rel = co.reliability(reg)
    # Preserve the original sample separately. Later reconciliations replace individual rulings.
    historical = F.get('historical_selection_counts')
    selection = historical or rel
    ts = third_stats(reg, adj, thr)
    kinds = unit_kinds(units)
    waiting = sum(1 for e in E for f in e.get('flags', []) if str(f).startswith('third_reader_disagrees'))
    disagree = len({e['id'] for e in E for f in e.get('flags', []) if str(f).startswith('rulings_disagree')})
    unj = sum(1 for e in live if e['status'] == 'UNJUDGED')
    spec_commit = F.get('spec_commit', '')
    day = F.get('date', '')

    # ---- status line
    if draft and F.get('draft_status'):
        status = '> **Draft (%s).** %s' % (day, F['draft_status'])
    elif draft:
        status = ('> **Draft — the check is still running (%s).** This page is a checkpoint, written so that the work so far is '
                  'kept in the repository. Final judgments and third readings are still being made, and the rulings have not yet '
                  'been checked against one another. The counts, the recommended readings and the list of decisions for the '
                  'owner can still change. The finished register replaces this page and says so here. '
                  'So far: %d of the %d differences have a final judgment, %d a third reading, %d have been read twice only%s.' % (
                      day, n_final, len(E), n_third, n_two,
                      ('; %d reports are not yet second-read' % unj) if unj else ''))
    else:
        status = ('> **Status: complete (%s).** Requested by the owner on 2026-12-04 (decision A-07: pause the build, full report '
                  'first). Checked against specification commit `%s`. No specification file has been edited and no application '
                  'code has been written; stage 01 starts when the owner releases the build.' % (day, spec_commit[:12]))

    # ---- preface: what this means for the build
    pre = []
    pre.append('### What this means for the build')
    pre.append('')
    pre.append('- **The build stays paused** until the owner releases it (decision A-07). Nothing in this register has been '
               'applied to the specification.')
    pre.append('- **To correct the specification first:** answer the %d questions in section 2, then work through '
               '[`spec_conflicts/CORRECTIONS.md`](spec_conflicts/CORRECTIONS.md), which lists every proposed correction under '
               'the file that would change, in line order, with the wording. After the edits, `python3 '
               'spec_conflicts/tools/sc.py recheck` reports which recorded passages no longer stand at their lines, that is, '
               'which entries have been closed or need another look.' % len(owner))
    pre.append('- **To release the build without correcting first:** each stage follows the recommended reading of every '
               'difference that touches it and, for the questions in section 2, the default in the last column; each is '
               'recorded in `DECISIONS.md` as a default, not as a decision. A stage whose gate cannot pass as written '
               '(section 4) stops and reports rather than weakening the gate.')
    pre.append('- **Where the weight is:** %d of the %d differences change a plan, a score, a dollar figure, access or stored '
               'history, or wait for the owner. %d affect interfaces and %d affect other build details. '
               '%d are editorial.' % (
                   sum(1 for e in live if e['needs_owner'] or (e['class'] == 'BEHAVIOR' and e['matter'] in co.MAT)), len(live),
                   sum(1 for e in live if not e['needs_owner'] and e['class'] == 'BEHAVIOR' and e['matter'] == 'INTERFACE'),
                   sum(1 for e in live if not e['needs_owner'] and e['class'] == 'BEHAVIOR' and e['matter'] == 'NONE'),
                   sum(1 for e in live if not e['needs_owner'] and e['class'] != 'BEHAVIOR')))
    if F.get('preface_extra'):
        pre.append(F['preface_extra'])
    preface = '\n'.join(pre)

    # ---- behavior note
    beh_note = ('"Changes the build" means that an implementer who follows one passage builds something observably different '
                'from one who follows the other: a computed value, a stored column, an id or hash, a name other code depends on, '
                'a refusal or reason code, or what a test expects. Where a recommendation goes against the literal order of '
                'authority (for example a schema description that the installed SQL contradicts), the entry says so and gives '
                'the reason.')

    # ---- method
    M = []
    M.append('**How the check was done.** The specification was cut into %d units, so that every file was read in full by a '
             'reader with one question: %d stage prompts, each checked against everything it names (`P00`–`P31`); %d reference '
             'pages or parts of pages (`R…`); %d schema files (`Y…`); %d units of hand-written SQL and its tests (`Q…`); %d '
             'censuses, each following one kind of name or number through every file (`X-…`: settings, policy keys, CLI '
             'commands, reason codes, API operations, acceptance ids, decision ids, numbers, module names, test names, fixtures); '
             'and %d smaller units (the repository\'s own tools and CI, the first cross-check of 2026-12-04 re-established with '
             'exact quotes, the parts three censuses had reported as not reached, and the differences found along the way).' % (
                 len(units), kinds.get('P', 0), kinds.get('R', 0), kinds.get('Y', 0), kinds.get('Q', 0), kinds.get('X', 0),
                 len(units) - sum(kinds.get(k, 0) for k in ('P', 'R', 'Y', 'Q', 'X'))))
    M.append('')
    M.append('1. **First reading.** A reader recorded each difference with quotations or an explicit claim of absence. A program checked '
             'quotations within one line of the cited ranges. The render resolves these offsets. %d reports were recorded.' % n_reports)
    M.append('2. **Second reading.** A second reader tried to refute each report by opening the files again: %d were confirmed, '
             '%d confirmed in part and %d refuted%s. %d of the reports were added by second readers themselves.' % (
                 st['CONFIRMED'], st['PARTLY'], st['REFUTED'],
                 (', %d are not yet second-read' % st['UNJUDGED']) if st.get('UNJUDGED') else '', added2))
    M.append('3. **Folding.** Reports that cite the same two passages are one difference. A further %d sets of reports were '
             'folded because a judge, a third reader or a checker found them to be the same difference, and %d reports were '
             'kept apart because one of them found they were not. That leaves %d differences that stand and %d groups that '
             'do not.' % (merges, splits, len(live), len(refuted)))
    M.append('4. **Final judgment.** %d differences and refuted groups were ruled on by a final judge '
             'given both earlier readings and told to re-open the files and overturn where warranted: every '
             'difference a second reader said needs the owner, every one the readers disagreed on, every one that changes a '
             'plan, a score, a dollar figure, access or stored history, random samples of the rest (5%% of the standing ones, '
             '20%% of the refuted ones), and every one on which the third reader disagreed with the second.' % n_final)
    M.append('5. **Third reading.** The other %d differences and refuted groups were read a third time, by a reader of the '
             'first kind working to the final judge\'s instructions. In all, the third reader ruled on %d and disagreed with '
             'the second reader on %d (%s); each of those went to the final judge%s.' % (
                 n_third, ts['groups'], ts['disagree'], pct(ts['disagree'], ts['groups']),
                 (', who sided with the third reader in %d, with the second in %d and with neither in %d' % (
                     ts['final_with_third'], ts['final_with_second'], ts['final_other'])) if ts['disagree_ruled'] else ''))
    if n_two:
        M.append('   %d differences or refuted reports have been read twice only.' % n_two)
    cp = F.get('completeness') or []
    if cp:
        notes_total = F.get('completeness_notes_total')
        if notes_total is None:
            notes_total = sum(c['notes'] for c in cp)
        M.append('6. **Completeness.** Readers and judges often mention a difference in their closing notes without recording '
                 'it. The original %d closing notes were read again, in %d passes: %d mentions. Of the resulting dispositions, %d were already in the '
                 'register, %d were not differences when checked against the files, and %d were real and missing; those were '
                 'recorded and went through the same readings (units %s). The passes found %s new differences in turn.%s' % (
                     notes_total, len(cp), sum(c['mentions'] for c in cp), sum(c['already'] for c in cp),
                     sum(c['not_a_difference'] for c in cp), sum(c['added'] for c in cp),
                     (lambda us: ', '.join('`%s`' % u for u in us[:-1]) + (' and ' if len(us) > 1 else '') + '`%s`' % us[-1])(
                         [c['unit'] for c in cp if c['added']]),
                     ', '.join(str(c['added']) for c in cp[:-1]) + (' and ' if len(cp) > 1 else '') + str(cp[-1]['added']),
                     (' ' + F['completeness_extra']) if F.get('completeness_extra') else ''))
    cs = F.get('consistency') or {}
    if cs:
        M.append('7. **Consistency.** Rulings are made one packet at a time, so two rulings can be right alone and wrong '
                 'together. %s' % cs.get('text', ''))
    M.append('')
    current = [row for row in rel.values() if isinstance(row, dict)]
    M.append('**Current final rulings by report ID.** Of %d ordinary rulings, %d upheld the report, %d upheld it in '
             'part and %d rejected it. The recommended side changed in %d. A folded difference may have several report IDs.' %
             tuple(sum(row[key] for row in current) for key in ('n', 'stands', 'partly', 'does_not_stand', 'recommend_changed')))
    M.append('')
    if historical:
        M.append('**Historical selection breakdown.** These %d judgments predate the latest reconciliations. %s '
                 'The reliability command groups unattributed judgments under `other`. It cannot reconstruct these samples.' %
                 (sum(row['n'] for row in historical.values()), F['historical_selection_source']))
    else:
        M.append('**Selection breakdown by reason for sending a report to the judge**')
    M.append('')
    M.append('| sent to the final judge because | judged | stands | stands in part | does not stand | recommended reading changed | '
             'owner question removed | owner question added |')
    M.append('| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |')
    names = (('disputed_or_owner', 'a reader asked for the owner, or readers disagreed'),
             ('third_reader_disagreed', 'the third reader disagreed with the second'),
             ('behavior_plan_score_money', 'it changes a plan, a score or a dollar figure'),
             ('behavior_access_history', 'it changes access or stored history'),
             ('sample_stand', 'random sample of the other standing differences'),
             ('sample_refuted', 'random sample of the refuted reports'),
             ('other', 'other (ruled together with a related difference)'))
    for k, lab in names:
        o = selection.get(k)
        if not o or not o['n']:
            continue
        M.append('| %s | %d | %d | %d | %d | %d | %d | %d |' % (lab, o['n'], o['stands'], o['partly'], o['does_not_stand'],
                                                             o['recommend_changed'], o['owner_removed'], o['owner_added']))
    M.append('')
    ss = selection.get('sample_stand') or {}
    sr = selection.get('sample_refuted') or {}
    if ss.get('n'):
        M.append('The two samples are the measure of what was *not* sent to the judge. Of %d standing differences drawn at '
                 'random, the judge found %d that do not stand, narrowed %d to a part and changed the recommended reading in %d. '
                 'Of %d refuted reports drawn at random, %d stayed refuted and %d were reinstated at least in part.' % (
                     ss['n'], ss['does_not_stand'], ss['partly'], ss['recommend_changed'],
                     sr.get('n', 0), sr.get('does_not_stand', 0), sr.get('n', 0) - sr.get('does_not_stand', 0)))
    if rel.get('reconciling_rulings'):
        M.append('')
        M.append('%d rulings are reconciling rulings: written after earlier rulings on the same or on linked differences were '
                 'compared and found not to agree. They replace the rulings they name and are marked in the entries.' % rel['reconciling_rulings'])
    method = '\n'.join(M)

    # ---- limits
    Lm = []
    Lm.append('- **It lists disagreements, not gaps.** A difference is recorded where two passages say different things about '
              'the same object, or where a gate or test cannot pass as written. A rule that is merely missing is recorded only '
              'where one place says the thing exists and the place that would have to contain it does not. The register does '
              'not judge whether the design is good.')
    Lm.append('- **The recommended reading is a proposal.** It follows the specification\'s own order of authority; where '
              'nothing of higher rank settles a difference the entry says NEITHER and, if the choice matters to the plant, asks '
              'the owner.')
    if ss.get('n'):
        Lm.append('- **Expected error in what was not sent to the final judge.** The sample above is small (%d standing '
                  'differences, %d refuted reports). On it, no standing difference was overturned outright, about one in %s was '
                  'narrowed to a part, and the recommended reading changed in about one in %s. The third reading was added to '
                  'catch these cases; it disagreed with the second reader on %s of what it read, and those went to the judge. '
                  'Some wrong details will remain among the entries marked "third reading" or "second reader" in the lists.' % (
                      ss['n'], sr.get('n', 0),
                      ('%d' % round(ss['n'] / float(ss['partly']))) if ss.get('partly') else 'none',
                      ('%d' % round(ss['n'] / float(ss['recommend_changed']))) if ss.get('recommend_changed') else 'none',
                      pct(ts['disagree'], ts['groups'])))
    Lm.append('- **Line numbers** are those of specification commit `%s`. After any edit, `sc.py recheck` finds the entries '
              'whose passages have moved or changed.' % spec_commit[:12])
    Lm.append('- **The owner\'s brief** (2026-12-04) differs from the specification in several places (fleet cap, cycle '
              'handling, the 15-minute limit, when the run starts, per-job points, retention). Those are not differences '
              'inside the specification and are not listed here; they are in `BRIEF_RECONCILIATION.md` and, for the economics, '
              'in `BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md`, next to this page.')
    for x in F.get('limits_extra') or []:
        Lm.append('- ' + x)
    if waiting or disagree or unj:
        Lm.append('- **Open at the time of rendering:** %d difference(s) where the third reader disagrees and the final judge '
                  'has not ruled yet; %d folded difference(s) whose rulings still differ in a detail; %d report(s) not yet '
                  'second-read.' % (waiting, disagree, unj))
    limits = '\n'.join(Lm)

    rerun = ('The ledger, the rulings and the tools are in [`spec_conflicts/`](spec_conflicts/README.md); the instructions each '
             'kind of reader received are in [`spec_conflicts/METHOD_READER_INSTRUCTIONS.md`](spec_conflicts/METHOD_READER_INSTRUCTIONS.md).\n\n'
             '```bash\n'
             'python3 focus-app/docs/execution/spec_conflicts/tools/sc.py status      # every unit: reports, second readings, refuted\n'
             'python3 focus-app/docs/execution/spec_conflicts/tools/sc.py recheck     # which recorded quotes no longer stand at their lines\n'
             'python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py merge        # counts by class and by what a difference affects\n'
             'python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py reliability  # current report-level counts\n'
             'python3 focus-app/docs/execution/spec_conflicts/tools/meta.py                    # refresh report metadata\n'
             'python3 focus-app/docs/execution/spec_conflicts/tools/consolidate.py render focus-app/docs/execution   # re-render these pages\n'
             '```')

    meta = {'status_line': status, 'preface': preface, 'behavior_note': beh_note, 'method': method, 'limits': limits, 'rerun': rerun}
    with open(os.path.join(ROOT, 'report_meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1, sort_keys=True)
    print('report_meta.json written (%s): %d differences stand, %d refuted, %d final, %d third, %d twice only; third readings %d, '
          'disagreements %d; waiting %d; rulings that differ %d' % (
              'draft' if draft else 'final', len(live), len(refuted), n_final, n_third, n_two, ts['groups'], ts['disagree'],
              waiting, disagree))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
