#!/usr/bin/env python3
"""Closing notes of every reader and judge of the specification check, and the index used to look a mention up.

Each reader and judge returned, besides its ledger entries, a short closing note: what it covered, what it left to
another unit, what it saw but did not record. A completeness pass reads those notes for differences that were
mentioned and never recorded. This tool collects the notes from the run journals and cuts them into chunks.

  notes.py build [RUNS_DIR]      out/notes/all_notes.txt: every returned note (run, reader label, text)
  notes.py chunks [--size N]     out/notes/chunk_NN.txt: notes not yet given to a completeness pass, in chunks of
                                 about N characters (default 42000); the notes given out are listed in
                                 out/notes/given.txt so that a later call only cuts what is new
  notes.py index                 out/notes/ledger_index.tsv: one line per ledger entry (id, second reading, class,
                                 title, both sides, group) for looking a mention up

Standard library only.
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sc  # noqa: E402
import consolidate as co  # noqa: E402

ND = os.path.join(co.OUT, 'notes')
DEFAULT_RUNS = os.environ.get('SC_RUNS_DIR', '')
TEXT_KEYS = ('notes', 'not_covered', 'coverage', 'remarks')


def scrub(s):
    s = re.sub(r'/tmp/build-session-[^\s`"\')]*?/scratchpad/sc/', '<ledger>/', s)
    s = re.sub(r'/tmp/build-session-[^\s`"\')]*?/scratchpad(?=[/\s.,;:)]|$)', '<scratch>', s)
    s = re.sub(r'/root/\.build-session/[^\s`"\')]*', '<session files>', s)
    s = re.sub(r'/path/of/the/session/checkout/?', '', s)
    return s


def flatten(label, res):
    """The note text of one returned result (a unit result, a judge result, or a list of them)."""
    out = []
    if isinstance(res, dict):
        head = []
        for k in ('unit', 'batch', 'chunk', 'judged', 'confirmed', 'refuted', 'added', 'stands', 'partly', 'does_not_stand',
                  'needs_owner', 'overturned', 'findings_total', 'complete', 'mentions', 'already_recorded'):
            if k in res and not isinstance(res[k], (dict, list)):
                head.append('%s=%s' % (k, res[k]))
        if head:
            out.append('(' + ' '.join(head) + ')')
        for k in TEXT_KEYS:
            v = res.get(k)
            if isinstance(v, str) and v.strip():
                out.append('%s: %s' % (k, v.strip()))
        for k, v in res.items():
            if isinstance(v, (dict, list)) and k not in ('added',):
                sub = flatten(label, v)
                if sub:
                    out.append(sub)
    elif isinstance(res, list):
        for x in res:
            sub = flatten(label, x)
            if sub:
                out.append(sub)
    elif isinstance(res, str) and len(res) > 40:
        out.append(res.strip())
    return '\n'.join(out)


def collect(runs_dir):
    items = []
    for d in sorted(os.listdir(runs_dir)):
        p = os.path.join(runs_dir, d, 'journal.jsonl')
        if not os.path.isfile(p):
            continue
        label = {}
        for line in open(p, encoding='utf-8'):
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get('type') == 'started':
                label[e.get('key')] = e.get('label') or '?'
            elif e.get('type') == 'result':
                text = flatten(label.get(e.get('key'), '?'), e.get('result'))
                if text.strip():
                    items.append((d, label.get(e.get('key'), '?'), scrub(text)))
    return items


def cmd_build(runs_dir):
    os.makedirs(ND, exist_ok=True)
    items = collect(runs_dir)
    with open(os.path.join(ND, 'all_notes.txt'), 'w', encoding='utf-8') as f:
        for d, lab, text in items:
            f.write('#### %s  %s\n%s\n\n' % (d, lab, text))
    print('notes of %d returned results -> out/notes/all_notes.txt' % len(items))
    return items


def cmd_chunks(runs_dir, size):
    items = cmd_build(runs_dir)
    gp = os.path.join(ND, 'given.txt')
    given = set(x.strip() for x in open(gp, encoding='utf-8')) if os.path.exists(gp) else set()
    new = [(d, lab, t) for d, lab, t in items if ('%s  %s' % (d, lab)) not in given]
    nb = max([int(m.group(1)) for m in (re.fullmatch(r'chunk_(\d+)\.txt', f) for f in os.listdir(ND)) if m] or [0])
    first = nb + 1
    cur, n = [], 0
    chunks = []
    for it in new:
        L = len(it[2]) + 40
        if cur and n + L > size:
            chunks.append(cur)
            cur, n = [], 0
        cur.append(it)
        n += L
    if cur:
        chunks.append(cur)
    for c in chunks:
        nb += 1
        with open(os.path.join(ND, 'chunk_%02d.txt' % nb), 'w', encoding='utf-8') as f:
            for d, lab, text in c:
                f.write('#### %s  %s\n%s\n\n' % (d, lab, text))
    with open(gp, 'a', encoding='utf-8') as f:
        for d, lab, _ in new:
            f.write('%s  %s\n' % (d, lab))
    print('%d note(s) not yet given out -> chunks %s' % (len(new), ' '.join('%02d' % k for k in range(first, nb + 1)) or 'none'))
    return 0


def cmd_index():
    reg = co.cmd_merge(quiet=True)
    recs = reg['records']
    gid = {m: g['id'] for g in reg['groups'] for m in g['members']}
    os.makedirs(ND, exist_ok=True)
    n = 0
    with open(os.path.join(ND, 'ledger_index.tsv'), 'w', encoding='utf-8') as f:
        f.write('id\tsecond_reading\tclass/matter/kind\ttitle\tside_A\tside_B\tgroup\n')
        for rid in sorted(recs, key=sc.natural_key if hasattr(sc, 'natural_key') else None):
            r = recs[rid]

            def side(s):
                if not s:
                    return ''
                return '%s:%s' % (s.get('file', ''), s.get('lines') or ('ABSENT' if s.get('absent') else ''))
            f.write('\t'.join([rid, r.get('status', ''), '%s/%s/%s' % (r.get('class'), r.get('matter'), r.get('kind')),
                               re.sub(r'\s+', ' ', r.get('title', '')), side(r.get('a')), side(r.get('b')),
                               ('group ' + gid[rid]) if gid.get(rid) and gid[rid] != rid else '']) + '\n')
            n += 1
    print('%d ledger entries -> out/notes/ledger_index.tsv' % n)
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        sys.exit(0)
    runs = next((x for x in a[1:] if not x.startswith('--') and os.path.isdir(x)), DEFAULT_RUNS)
    if a[0] == 'build':
        cmd_build(runs)
    elif a[0] == 'chunks':
        sys.exit(cmd_chunks(runs, int(a[a.index('--size') + 1]) if '--size' in a else 42000))
    elif a[0] == 'index':
        sys.exit(cmd_index())
    else:
        print('unknown command %r' % a[0])
        sys.exit(2)
