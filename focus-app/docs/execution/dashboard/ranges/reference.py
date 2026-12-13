"""Trusted offline reconciliation from raw frozen inventory and current outcome history."""

from collections import Counter, defaultdict
from itertools import groupby

from lab import CAUSES


def reconcile(db, q, result):
    """Audit only after a permitted synthetic read. No summary table or summary SQL."""
    sql = """SELECT o.id,o.slot,o.policy,o.day,i.job,i.minutes,i.added,j.status,j.cause,j.revision
        FROM obligations o JOIN inventory i ON i.id=o.id
        LEFT JOIN outcomes j ON j.id=i.id AND j.job=i.job
        AND j.revision=(SELECT MAX(x.revision) FROM outcomes x WHERE x.id=i.id AND x.revision<=?)
        WHERE o.building=? AND o.day>=? AND o.day<=?"""
    params = [result["revision"], q.building, q.first.isoformat(), q.last.isoformat()]
    for name in ("team", "shift", "position"):
        value = getattr(q, name)
        if value is not None:
            sql += " AND o." + name + "=?"
            params.append(value)
    cursor = db.execute(sql + " ORDER BY o.day,o.id,i.job", params)
    totals = defaultdict(Counter)
    previous_slot = None
    n = 0
    for _, records in groupby(cursor, key=lambda r: r["id"]):
        rows = list(records)
        first = rows[0]
        item = totals[first["policy"]]
        n += len(rows)
        item["slices"] += 1
        item["shifts"] += int(first["slot"] != previous_slot)
        previous_slot = first["slot"]
        complete = True
        item["corrected_slices"] += int((first["revision"] or 0) > 1)
        item["missing_slices"] += int(first["status"] is None)
        for r in rows:
            value = r["minutes"]
            item["planned"] += value
            item["approved_added" if r["added"] else "frozen"] += value
            if r["status"] == "VERIFIED":
                item["verified"] += value
            elif r["status"] == "MISSED":
                item[r["cause"]] += value
            else:
                complete = False
                item["unresolved"] += value
                if r["status"] is not None:
                    item[r["status"].lower() + "_units"] += 1
        if complete:
            for r in rows:
                item["complete_planned"] += r["minutes"]
                if r["status"] == "VERIFIED":
                    item["complete_verified"] += r["minutes"]

    def match(test):
        if not test:
            raise ValueError("DETAIL_SUMMARY_DISAGREEMENT")

    match(set(totals) == {p["policy"] for p in result["policies"]})
    for g in result["policies"]:
        c = totals[g["policy"]]
        for k in (
            "shifts",
            "slices",
            "corrected_slices",
            "frozen",
            "approved_added",
            "planned",
            "missing_slices",
            "unknown_units",
            "pending_units",
            "unresolved",
        ):
            match(c[k] == g[k])
        if c["unresolved"] < c["planned"]:
            match(g["verified_observed"] == c["verified"])
            match(g["observed_miss_by_primary_cause"] == {k: c[k] for k in CAUSES})
        else:
            match(g["verified_observed"] is None and g["observed_miss_by_primary_cause"] is None)
        if c["unresolved"]:
            match(g["verified_fraction"] is None)
        else:
            num, den = g["verified_fraction"]
            match(num * c["planned"] == den * c["verified"])
        partial = g["complete_slices_only"]
        match(partial["planned"] == c["complete_planned"])
        if partial["planned"]:
            match(partial["verified"] == c["complete_verified"])
            num, den = partial["fraction"]
            match(num * c["complete_planned"] == den * c["complete_verified"])
    return n
