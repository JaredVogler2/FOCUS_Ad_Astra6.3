#!/usr/bin/env python3
"""Ledger of specification-conflict findings (one folder per checking unit).

Every finding quotes both sides by file and line; this tool refuses a finding whose quote does not stand at the cited
lines, so everything in the ledger is mechanically citation-checked. Standard library only.

  sc.py resume  UNIT                 what an interrupted run left (or DONE)
  sc.py add     UNIT FILE [--by sweep|verify]   FILE = one JSON object, a JSON array, or JSON lines
  sc.py list    UNIT
  sc.py locate  SPEC_FILE "quote"    line range where the quote stands
  sc.py packet  UNIT [--from N --to M] [--by sweep|verify] [--all] [--ctx 6]   entries with cited lines in context
  sc.py verdict UNIT FILE            FILE = JSON array / object / JSON lines of verdicts
  sc.py done    UNIT FILE            close the sweep of a unit (FILE = JSON summary)
  sc.py verified UNIT FILE [--part K]
  sc.py status                       all units
  sc.py recheck [--all]              after the specification changed: which recorded quotes no longer stand
  sc.py unit    UNIT                 the unit's definition (what to check)
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _spec_root():
    """$SC_SPEC, else the nearest folder above this tool that holds the specification, else the build session's path."""
    if os.environ.get('SC_SPEC'):
        return os.environ['SC_SPEC']
    d = ROOT
    for _ in range(8):
        d = os.path.dirname(d)
        if os.path.isfile(os.path.join(d, 'AGENTS.md')) and os.path.isdir(os.path.join(d, 'prompts')):
            return d
    return os.getcwd()


SPEC = _spec_root()
UNITS = os.path.join(ROOT, 'units')
CLASSES = ('BEHAVIOR', 'EDITORIAL')
MATTERS = ('PLAN', 'SCORE', 'MONEY', 'ACCESS', 'HISTORY', 'INTERFACE', 'NONE')
RECS = ('A', 'B', 'NEITHER', 'BOTH_COMPATIBLE')
KINDS = ('CONTRADICTION', 'CANNOT_PASS', 'MISSING', 'STALE_COUNT', 'BROKEN_REFERENCE', 'WRONG_VALUE', 'OTHER')
VERDICTS = ('CONFIRMED', 'PARTLY', 'REFUTED')
_cache = {}


def die(msg, code=2):
    print('ERROR: ' + msg)
    sys.exit(code)


def udir(unit):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,23}', unit):
        die('bad unit id %r' % unit)
    d = os.path.join(UNITS, unit)
    os.makedirs(d, exist_ok=True)
    return d


def jl_read(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
    return out


def jl_append(path, obj):
    # one write() call on a descriptor opened for appending: several readers save into the same file at the same
    # time, and a line must never be interleaved with another reader's line
    data = (json.dumps(obj, ensure_ascii=False, sort_keys=True) + '\n').encode('utf-8')
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        n = os.write(fd, data)
        if n != len(data):
            raise IOError('short write to %s (%d of %d bytes)' % (path, n, len(data)))
        os.fsync(fd)
    finally:
        os.close(fd)


def load_items(path):
    text = open(path, encoding='utf-8').read().strip()
    if not text:
        return []
    try:
        v = json.loads(text)
        return v if isinstance(v, list) else [v]
    except json.JSONDecodeError:
        return [json.loads(l) for l in text.splitlines() if l.strip()]


def loose(s):
    s = s.replace(' ', ' ').replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
    s = s.replace('–', '-').replace('—', '-').replace('−', '-').replace('‑', '-')
    s = s.replace('`', '').replace('*', '').replace('\\|', '|')
    return re.sub(r'\s+', ' ', s).strip()


def spec_lines(rel):
    if rel not in _cache:
        rel_n = os.path.normpath(rel)
        if rel_n.startswith('..') or os.path.isabs(rel_n):
            raise ValueError('path must be relative to the specification root: %r' % rel)
        if rel_n.split(os.sep)[0] == 'focus-app':
            raise ValueError('focus-app/ is not part of the specification: %r' % rel)
        p = os.path.join(SPEC, rel_n)
        if not os.path.isfile(p):
            raise ValueError('no such specification file: %r' % rel)
        with open(p, encoding='utf-8', errors='replace') as f:
            _cache[rel] = f.read().split('\n')
    return _cache[rel]


def parse_lines(spec):
    spans = []
    for part in re.split(r'[;,]', str(spec).replace('–', '-').replace('—', '-')):
        part = part.strip().lstrip('Ll').strip()
        if not part:
            continue
        m = re.fullmatch(r'(\d+)\s*(?:-|\.\.|to)\s*(\d+)', part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
        elif part.isdigit():
            a = b = int(part)
        else:
            raise ValueError('cannot read line spec %r' % spec)
        spans.append((min(a, b), max(a, b)))
    if not spans:
        raise ValueError('empty line spec')
    return spans


def pieces_of(quote):
    parts = [loose(p) for p in re.split(r'\s*(?:\.\.\.|…|\[\.\.\.\]|\[…\])\s*', quote)]
    return [p for p in parts if len(p) >= 4]


def find_in(lines, lo, hi, pieces):
    """True when all pieces stand, in order, within lines lo..hi (1-based, inclusive)."""
    text = loose(' '.join(lines[max(0, lo - 1):hi]))
    pos = 0
    for p in pieces:
        i = text.find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def cited_span(side):
    """Resolve a quote within the one-line tolerance accepted by check_side.

    Preserve an exact citation, including disjoint ranges. For an off-by-one
    citation return the tight matching range without changing the ledger.
    """
    if not (side.get('quote') or '').strip():
        return None
    spans = parse_lines(side['lines'])
    lo, hi = min(a for a, _ in spans), max(b for _, b in spans)
    lines = spec_lines(side['file'])
    pieces = pieces_of(side['quote'])
    if find_in(lines, lo, hi, pieces):
        return side['lines']
    lo, hi = max(1, lo - 1), min(len(lines), hi + 1)
    if not find_in(lines, lo, hi, pieces):
        return None
    while lo < hi and find_in(lines, lo + 1, hi, pieces):
        lo += 1
    while lo < hi and find_in(lines, lo, hi - 1, pieces):
        hi -= 1
    return str(lo) if lo == hi else '%d-%d' % (lo, hi)


def locate(lines, pieces):
    """Smallest line range (grown from each start line) that holds all pieces in order; None when absent."""
    n = len(lines)
    first = pieces[0][:40]
    for start in range(1, n + 1):
        if first[:12] not in loose(' '.join(lines[start - 1:start + 1])):
            continue
        for width in range(0, 60):
            if start + width > n:
                break
            if find_in(lines, start, start + width, pieces):
                lo = start
                while lo < start + width and find_in(lines, lo + 1, start + width, pieces):
                    lo += 1
                return (lo, start + width)
    for width in (3, 8, 20, 60):
        for start in range(1, n + 1, max(1, width // 2)):
            if find_in(lines, start, min(n, start + width), pieces):
                return (start, min(n, start + width))
    return None


def check_side(side, name, need_quote=True):
    """Validate one cited side in place. Returns a list of error strings."""
    if not isinstance(side, dict):
        return ['%s must be an object {file, lines, quote}' % name]
    errs = []
    f = side.get('file')
    if not f or not isinstance(f, str):
        return ['%s.file missing' % name]
    try:
        lines = spec_lines(f)
    except ValueError as e:
        return ['%s: %s' % (name, e)]
    quote = side.get('quote') or ''
    if not quote.strip():
        if side.get('absent'):
            return []
        if need_quote:
            return ['%s.quote missing (or give "absent": what you searched for and where, when the point is that the file lacks it)' % name]
        return []
    pcs = pieces_of(quote)
    if not pcs:
        return ['%s.quote too short to check' % name]
    try:
        spans = parse_lines(side.get('lines', ''))
    except ValueError as e:
        spans = None
        errs.append('%s.lines: %s' % (name, e))
    if spans:
        lo, hi = min(a for a, _ in spans), max(b for _, b in spans)
        if hi > len(lines):
            spans = None
        elif find_in(lines, lo, hi, pcs):
            return []
        elif (span := cited_span(side)) is not None:
            side['lines'] = span
            side['lines_corrected'] = True
            return []
    found = locate(lines, pcs)
    if found:
        side['lines'] = '%d' % found[0] if found[0] == found[1] else '%d-%d' % found
        side['lines_corrected'] = True
        return []
    return ['%s: quote not found in %s (first words: %r). Copy the text exactly from the file; use "..." only between '
            'verbatim pieces; `sc.py locate %s "<words>"` finds the lines.' % (name, f, quote[:60], f)]


def validate_finding(o, legacy=False):
    errs = []
    if not isinstance(o, dict):
        return ['not an object']
    if not str(o.get('title', '')).strip():
        errs.append('title missing')
    if o.get('class') not in CLASSES:
        errs.append('class must be one of %s' % (CLASSES,))
    if not legacy:
        if o.get('matter') not in MATTERS:
            errs.append('matter must be one of %s' % (MATTERS,))
        if o.get('recommend') not in RECS:
            errs.append('recommend must be one of %s' % (RECS,))
        for k in ('depends', 'basis', 'correction'):
            if not str(o.get(k, '')).strip():
                errs.append('%s missing' % k)
    if o.get('kind', 'CONTRADICTION') not in KINDS:
        errs.append('kind must be one of %s' % (KINDS,))
    errs += check_side(o.get('a'), 'a')
    errs += check_side(o.get('b'), 'b')
    oth = o.get('others') or []
    if not isinstance(oth, list):
        errs.append('others must be a list')
    else:
        kept = []
        for i, s in enumerate(oth):
            e = check_side(s, 'others[%d]' % i, need_quote=False)
            if e:
                o.setdefault('others_dropped', []).append(e[0])
            else:
                kept.append(s)
        o['others'] = kept
    return errs


def key_of(o):
    a, b = o.get('a', {}), o.get('b', {})
    return (a.get('file'), str(a.get('lines')), b.get('file'), str(b.get('lines')), b.get('absent', '')[:40] if b.get('absent') else '')


def cmd_add(unit, path, by='sweep', legacy=False):
    d = udir(unit)
    led = os.path.join(d, 'findings.jsonl')
    have = jl_read(led)
    keys = {key_of(o): o['id'] for o in have}
    n_s = sum(1 for o in have if o.get('by') != 'verify')
    n_v = sum(1 for o in have if o.get('by') == 'verify')
    ok = bad = dup = 0
    for i, o in enumerate(load_items(path), 1):
        errs = validate_finding(o, legacy=legacy)
        if errs:
            bad += 1
            print('REJECTED #%d %r:' % (i, str(o.get('title', ''))[:70] if isinstance(o, dict) else ''))
            for e in errs:
                print('   - ' + e)
            continue
        k = key_of(o)
        if k in keys:
            dup += 1
            print('DUPLICATE #%d of %s (same cited lines) - not added' % (i, keys[k]))
            continue
        if by == 'verify':
            n_v += 1
            o['id'] = '%s-V%02d' % (unit, n_v)
        else:
            n_s += 1
            o['id'] = '%s-%02d' % (unit, n_s)
        o['by'] = by
        o['unit'] = unit
        if o.get('orig_id') is None:
            o.pop('orig_id', None)
        jl_append(led, o)
        keys[k] = o['id']
        ok += 1
        fixed = [s for s in ('a', 'b') if o[s].get('lines_corrected')]
        print('OK %s  %s%s' % (o['id'], o['title'][:90], ('   [lines corrected for side %s]' % ','.join(fixed)) if fixed else ''))
    print('added %d, rejected %d, duplicates %d; ledger now holds %d' % (ok, bad, dup, len(have) + ok))
    return 0 if not bad else 1


def latest_verdicts(d):
    out = {}
    for v in jl_read(os.path.join(d, 'verdicts.jsonl')):
        out[v['id']] = v
    return out


def cmd_resume(unit):
    d = udir(unit)
    dn = os.path.join(d, 'DONE.json')
    if os.path.exists(dn):
        print('DONE - this unit was already swept. Summary:')
        print(open(dn, encoding='utf-8').read())
        return 0
    have = jl_read(os.path.join(d, 'findings.jsonl'))
    print('NOT DONE. Findings already in the ledger: %d' % len(have))
    for o in have:
        print('  %s [%s] %s  (a %s:%s | b %s:%s)' % (o['id'], o['class'][:3], o['title'][:100], o['a']['file'], o['a'].get('lines'),
                                                   o['b']['file'], o['b'].get('lines')))
    pm = os.path.join(d, 'progress.md')
    if os.path.exists(pm):
        print('--- progress.md (what the interrupted run had finished) ---')
        print(open(pm, encoding='utf-8').read())
    else:
        print('(no progress.md: nothing finished yet - start from the beginning)')
    extra = [f for f in sorted(os.listdir(d)) if f not in ('findings.jsonl', 'progress.md')]
    if extra:
        print('--- other files in %s: %s' % (d, ', '.join(extra[:40])))
    return 0


def cmd_list(unit):
    d = udir(unit)
    vs = latest_verdicts(d)
    for o in jl_read(os.path.join(d, 'findings.jsonl')):
        v = vs.get(o['id'])
        print('%s [%s/%s]%s %s' % (o['id'], o['class'][:3], o.get('matter') or '-', (' {%s}' % v['verdict']) if v else '', o['title']))
    return 0


def ctx_block(side, ctx):
    try:
        lines = spec_lines(side['file'])
    except ValueError as e:
        return ['      (%s)' % e]
    if not (side.get('quote') or '').strip():
        return ['      ABSENT, the reader says: %s' % side.get('absent', '')]
    try:
        spans = parse_lines(side.get('lines', ''))
    except ValueError:
        return ['      (unreadable line spec %r)' % side.get('lines')]
    lo = max(1, min(a for a, _ in spans) - ctx)
    hi = min(len(lines), max(b for _, b in spans) + ctx)
    cited = set()
    for a, b in spans:
        cited.update(range(a, b + 1))
    out = []
    for n in range(lo, hi + 1):
        t = lines[n - 1]
        if len(t) > 420:
            t = t[:420] + ' ...[cut]'
        out.append('   %s%5d| %s' % ('>>' if n in cited else '  ', n, t))
    return out


def cmd_packet(unit, lo=None, hi=None, by=None, all_=False, ctx=6):
    d = udir(unit)
    vs = latest_verdicts(d)
    items = [o for o in jl_read(os.path.join(d, 'findings.jsonl')) if (by is None or o.get('by', 'sweep') == by)]
    sel = []
    for pos, o in enumerate(items, 1):
        if lo and pos < lo or hi and pos > hi:
            continue
        if not all_ and o['id'] in vs:
            continue
        sel.append(o)
    print('# Verification packet for unit %s: %d entr%s to judge (of %d in range; entries that already have a verdict are left out)'
          % (unit, len(sel), 'y' if len(sel) == 1 else 'ies', len(items)))
    for o in sel:
        print('\n' + '=' * 110)
        print('ENTRY %s   class=%s matter=%s kind=%s   stages=%s' % (o['id'], o['class'], o.get('matter'), o.get('kind', 'CONTRADICTION'),
                                                                   ','.join(o.get('stages') or [])))
        print('TITLE: ' + o['title'])
        for nm in ('a', 'b'):
            s = o[nm]
            print('SIDE %s: %s lines %s' % (nm.upper(), s['file'], s.get('lines')))
            if (s.get('quote') or '').strip():
                print('   quoted: ' + s['quote'].strip()[:900])
            print('\n'.join(ctx_block(s, ctx)))
        for s in o.get('others') or []:
            print('OTHER (%s): %s lines %s' % (s.get('agrees', s.get('agrees_with', '?')), s['file'], s.get('lines')))
            if (s.get('quote') or '').strip():
                print('   quoted: ' + s['quote'].strip()[:500])
        for k, lab in (('depends', 'WHAT DEPENDS ON IT'), ('recomputed', 'RECOMPUTED'), ('safer', 'SAFER READING'),
                       ('recommend', 'FIRST READER RECOMMENDS'), ('basis', 'BASIS'), ('correction', 'PROPOSED CORRECTION'),
                       ('owner_question', 'OWNER QUESTION')):
            if o.get(k):
                print('%s: %s' % (lab, str(o[k]).strip()))
    return 0


def cmd_verdict(unit, path):
    d = udir(unit)
    ids = {o['id'] for o in jl_read(os.path.join(d, 'findings.jsonl'))}
    ok = bad = 0
    for i, v in enumerate(load_items(path), 1):
        errs = []
        if not isinstance(v, dict):
            errs.append('not an object')
        else:
            if v.get('id') not in ids:
                errs.append('unknown id %r' % v.get('id'))
            if v.get('verdict') not in VERDICTS:
                errs.append('verdict must be one of %s' % (VERDICTS,))
            if not str(v.get('reason', '')).strip():
                errs.append('reason missing')
            if v.get('verdict') in ('CONFIRMED', 'PARTLY'):
                if v.get('class') not in CLASSES:
                    errs.append('class must be one of %s' % (CLASSES,))
                if v.get('matter') not in MATTERS:
                    errs.append('matter must be one of %s' % (MATTERS,))
                if v.get('recommend') not in RECS:
                    errs.append('recommend must be one of %s' % (RECS,))
                for k in ('basis', 'correction'):
                    if not str(v.get(k, '')).strip():
                        errs.append('%s missing' % k)
                if not isinstance(v.get('needs_owner'), bool):
                    errs.append('needs_owner must be true or false')
        if errs:
            bad += 1
            print('REJECTED verdict #%d (%s): %s' % (i, v.get('id') if isinstance(v, dict) else '?', '; '.join(errs)))
            continue
        jl_append(os.path.join(d, 'verdicts.jsonl'), v)
        ok += 1
    vs = latest_verdicts(d)
    print('verdicts stored %d, rejected %d; entries with a verdict: %d of %d' % (ok, bad, len(vs), len(ids)))
    return 0 if not bad else 1


def cmd_close(unit, path, name):
    d = udir(unit)
    summary = load_items(path)[0] if path else {}
    have = jl_read(os.path.join(d, 'findings.jsonl'))
    summary['unit'] = unit
    summary['findings_in_ledger'] = len(have)
    summary['verdicts_in_ledger'] = len(latest_verdicts(d))
    with open(os.path.join(d, name), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1, sort_keys=True)
    print('%s written for %s (%d findings, %d with a verdict)' % (name, unit, len(have), summary['verdicts_in_ledger']))
    return 0


def cmd_status():
    if not os.path.isdir(UNITS):
        print('no units yet')
        return 0
    tot = [0, 0, 0, 0, 0]
    print('%-8s %5s %5s %5s %5s %5s  %s' % ('unit', 'found', 'judgd', 'conf', 'refut', 'added', 'state'))
    for u in sorted(os.listdir(UNITS)):
        d = os.path.join(UNITS, u)
        if not os.path.isdir(d):
            continue
        have = jl_read(os.path.join(d, 'findings.jsonl'))
        vs = latest_verdicts(d)
        conf = sum(1 for v in vs.values() if v['verdict'] != 'REFUTED')
        ref = sum(1 for v in vs.values() if v['verdict'] == 'REFUTED')
        added = sum(1 for o in have if o.get('by') == 'verify')
        state = []
        if os.path.exists(os.path.join(d, 'DONE.json')):
            try:
                dj = json.load(open(os.path.join(d, 'DONE.json'), encoding='utf-8'))
                state.append('swept' if dj.get('complete', True) else 'swept-PARTIAL')
            except Exception:
                state.append('swept?')
        elif have or os.path.exists(os.path.join(d, 'progress.md')):
            state.append('sweep-interrupted')
        vparts = sorted(f for f in os.listdir(d) if f.startswith('VERIFIED'))
        if vparts:
            state.append('verified(%d)' % len(vparts))
        print('%-8s %5d %5d %5d %5d %5d  %s' % (u, len(have), len(vs), conf, ref, added, ' '.join(state) or '-'))
        for i, x in enumerate((len(have), len(vs), conf, ref, added)):
            tot[i] += x
    print('%-8s %5d %5d %5d %5d %5d' % ('TOTAL', *tot))
    return 0


def cmd_recheck(verbose=False):
    """After the specification has been edited: which recorded quotes still stand at (or near) their cited lines?"""
    import copy
    tot = same = moved = gone = 0
    exact = adjacent = absent = 0
    rows = []
    for u in sorted(os.listdir(UNITS)):
        d = os.path.join(UNITS, u)
        if not os.path.isdir(d):
            continue
        vs = latest_verdicts(d)
        for o in jl_read(os.path.join(d, 'findings.jsonl')):
            if vs.get(o['id'], {}).get('verdict') == 'REFUTED':
                continue
            tot += 1
            state = []
            for nm in ('a', 'b'):
                side = copy.deepcopy(o.get(nm) or {})
                if not (side.get('quote') or '').strip():
                    absent += 1
                    state.append('absent')
                    continue
                span = cited_span(side)
                if span is not None:
                    if span == side['lines']:
                        exact += 1
                    else:
                        adjacent += 1
                    state.append('same')
                    continue
                side.pop('lines_corrected', None)
                errs = check_side(side, nm)
                state.append('gone' if errs else ('moved to %s' % side['lines'] if side.get('lines_corrected') else 'same'))
            if 'gone' in state:
                gone += 1
                rows.append((o['id'], state, o['title']))
            elif any(x.startswith('moved') for x in state):
                moved += 1
                if verbose:
                    rows.append((o['id'], state, o['title']))
            else:
                same += 1
    print('entries checked %d: no passage moved beyond one line %d; still stand but moved %d; '
          'a quoted passage is no longer in its file %d' % (tot, same, moved, gone))
    print('primary sides: %d match the cited range, %d match within one line, %d recorded absences (no quote)' %
          (exact, adjacent, absent))
    for i, st, t in rows:
        print('  %-10s A %-18s B %-18s %s' % (i, st[0], st[1], t[:110]))
    return 0


def main(argv):
    if len(argv) < 2 or argv[1] in ('-h', '--help', 'help'):
        print(__doc__)
        print('Finding object:\n' + FINDING_HELP + '\nVerdict object:\n' + VERDICT_HELP)
        return 0
    cmd, args = argv[1], argv[2:]

    def opt(name, default=None, flag=False):
        if name in args:
            i = args.index(name)
            if flag:
                args.pop(i)
                return True
            val = args[i + 1]
            del args[i:i + 2]
            return val
        return False if flag else default
    if cmd == 'status':
        return cmd_status()
    if cmd == 'recheck':
        return cmd_recheck(verbose='--all' in args)
    if cmd == 'unit':
        defs = json.load(open(os.path.join(ROOT, 'units.json'), encoding='utf-8'))
        if not args or args[0] not in defs:
            die('no definition for unit %r in units.json' % (args[0] if args else None))
        print(json.dumps(defs[args[0]], ensure_ascii=False, indent=1))
        return 0
    if cmd == 'locate':
        if len(args) < 2:
            die('usage: sc.py locate SPEC_FILE "quote"')
        try:
            lines = spec_lines(args[0])
        except ValueError as e:
            die(str(e))
        found = locate(lines, pieces_of(' '.join(args[1:])) or ['\x00'])
        print('not found' if not found else '%s lines %d-%d' % (args[0], found[0], found[1]))
        return 0 if found else 1
    if not args:
        die('unit id missing')
    unit = args.pop(0)
    if cmd == 'resume':
        return cmd_resume(unit)
    if cmd == 'list':
        return cmd_list(unit)
    if cmd == 'add':
        by = opt('--by', 'sweep')
        legacy = opt('--legacy', flag=True)
        if by not in ('sweep', 'verify') or not args:
            die('usage: sc.py add UNIT FILE [--by sweep|verify]')
        return cmd_add(unit, args[0], by=by, legacy=legacy)
    if cmd == 'packet':
        lo, hi, by, ctx = opt('--from'), opt('--to'), opt('--by'), int(opt('--ctx', 6))
        return cmd_packet(unit, int(lo) if lo else None, int(hi) if hi else None, by, opt('--all', flag=True), ctx)
    if cmd == 'verdict':
        if not args:
            die('usage: sc.py verdict UNIT FILE')
        return cmd_verdict(unit, args[0])
    if cmd == 'done':
        return cmd_close(unit, args[0] if args else None, 'DONE.json')
    if cmd == 'verified':
        part = opt('--part', '')
        return cmd_close(unit, args[0] if args else None, 'VERIFIED%s.json' % part)
    die('unknown command %r' % cmd)


FINDING_HELP = '''  {"title": "one sentence naming the disagreement",
   "class": "BEHAVIOR" | "EDITORIAL",
   "matter": "PLAN" | "SCORE" | "MONEY" | "ACCESS" | "HISTORY" | "INTERFACE" | "NONE",
   "kind": "CONTRADICTION" | "CANNOT_PASS" | "MISSING" | "STALE_COUNT" | "BROKEN_REFERENCE" | "WRONG_VALUE" | "OTHER",
   "a": {"file": "path from the specification root", "lines": "12-14", "quote": "text copied exactly"},
   "b": {"file": "...", "lines": "...", "quote": "..."}        (or, when the point is that the file LACKS it:
        {"file": "the file that would have to contain it", "absent": "what you searched for, and how"}),
   "others": [{"file": "...", "lines": "...", "quote": "...", "agrees": "A" | "B" | "NEITHER"}],     (optional)
   "depends": "what an implementer would build, store, compute, refuse or show differently depending on the side",
   "recomputed": "printed value versus the value you recomputed",                                    (optional)
   "safer": "the reading that withholds work or scores UNKNOWN rather than guessing",                (optional)
   "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "why, under the authority order",
   "correction": "the smallest change of the specification that removes it: file, line, old text -> new text",
   "stages": ["01", "24"]}                                                                           (optional)'''
VERDICT_HELP = '''  {"id": "P03-07", "verdict": "CONFIRMED" | "PARTLY" | "REFUTED",
   "reason": "what you checked; for REFUTED the passage that refutes it (file and line)",
   "class": "BEHAVIOR" | "EDITORIAL", "matter": "...", "recommend": "A" | "B" | "NEITHER" | "BOTH_COMPATIBLE",
   "basis": "...", "settled_by": "id or file of the higher authority that settles it, else empty",
   "needs_owner": true | false, "owner_question": "one plain sentence, when needs_owner",
   "impact": "what goes wrong in the build if the wrong side is taken",
   "correction": "file, line, old text -> new text (both alternatives when NEITHER)"}
  (class, matter, recommend, basis, correction, needs_owner are required unless the verdict is REFUTED)'''

if __name__ == '__main__':
    sys.exit(main(sys.argv))
