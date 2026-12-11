#!/usr/bin/env python3
"""Check that every ruling a judge or third reader wrote into its work folder is stored, and stored under the id of
the report it was written on (a ruling's "A" and "B" are the sides of that report).

    python3 checksaved.py            report only
    python3 checksaved.py --repair   restore the id of stored lines that carry another id than the one written,
                                     and store rulings that are in a work folder but not in the store

Exit code 0 when nothing is wrong (or everything was repaired)."""
import glob
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sc  # noqa: E402

OUT = os.path.join(os.path.dirname(HERE), 'out')


def norm(v):
    d = {k: v[k] for k in v if k not in ('id', '_id_restored_from')}
    for k in ('same_as', 'reconciles'):
        if isinstance(d.get(k), str):
            d[k] = [x for x in re.split(r'[\s,;]+', d[k]) if x]
    return json.dumps(d, sort_keys=True, ensure_ascii=False)


def main(argv):
    repair = '--repair' in argv
    reg = json.load(open(os.path.join(OUT, 'register.json'), encoding='utf-8'))
    recs = reg['records']
    wrong = 0
    # work_NNN / twork_NNN: packets of a final judge / a third reader; rwork_NNN / rtwork_NNN: reconciliation packets
    for fn, pats in (('adjudications.jsonl', ('work_*', 'rwork_*')), ('third_readings.jsonl', ('twork_*', 'rtwork_*'))):
        p = os.path.join(OUT, fn)
        stored = list(sc.jl_read(p))
        written = {}
        for d in sorted(x for pat in pats for x in glob.glob(os.path.join(OUT, 'adj', pat))):
            for f in sorted(glob.glob(os.path.join(d, '*.json'))):
                try:
                    items = sc.load_items(f)
                except Exception as ex:  # a half-written file of a reader still at work
                    print('   cannot load %s (%s)' % (os.path.relpath(f, OUT), ex))
                    continue
                for it in items:
                    if isinstance(it, dict) and 'id' in it and it.get('ruling'):
                        written.setdefault(norm(it), set()).add(it['id'])
        have = {}
        for v in stored:
            have.setdefault(norm(v), set()).add(v['id'])
        moved = []
        out = []
        for i, v in enumerate(stored):
            o = written.get(norm(v))
            if o and v['id'] not in o and len(o) == 1 and next(iter(o)) in recs:
                moved.append((i, v['id'], next(iter(o))))
                w = dict(v)
                w['_id_restored_from'] = v['id']
                w['id'] = next(iter(o))
                out.append(w)
            else:
                out.append(v)
        # a draft that the same reader later replaced (another text stored under the same id) is not missing
        ids_stored = {v['id'] for v in out}
        missing = [(k, x) for k, o in written.items() for x in sorted(o)
                   if x in recs and k not in have and x not in ids_stored]
        print('%s: %d stored line(s); %d written in work folders; stored under another id than written: %d; written but not stored: %d' % (
            fn, len(stored), sum(len(o) for o in written.values()), len(moved), len(missing)))
        for i, a, b in moved:
            print('   line %d stored as %s, written on %s' % (i + 1, a, b))
        for k, x in missing:
            print('   not stored: ruling written on %s' % x)
        wrong += len(moved) + len(missing)
        if repair and (moved or missing):
            shutil.copy(p, p + '.before_repair')
            for k, x in missing:
                v = json.loads(k)
                v['id'] = x
                out.append(v)
            with open(p, 'w', encoding='utf-8') as f:
                for v in out:
                    f.write(json.dumps(v, ensure_ascii=False, sort_keys=True) + '\n')
            print('   repaired')
            wrong -= len(moved) + len(missing)
    return 1 if wrong else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
