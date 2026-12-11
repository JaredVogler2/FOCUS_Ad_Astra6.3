"""Independent recheck of every number used in BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md.
Run: python3 -I recheck.py  (exact arithmetic: Decimal / Fraction only for money)."""
import csv, hashlib, os
_HERE = os.path.dirname(os.path.abspath(__file__))
from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN
from fractions import Fraction
from collections import Counter, defaultdict

# the specification root is four folders above this file (focus-app/evidence/00/economics_addendum)
ROOT = os.path.join(_HERE, "..", "..", "..", "..", "fixtures", "economics") + os.sep


def rows(name):
    with open(ROOT + name, encoding="utf-8", newline="") as f:
        r = list(csv.reader(f))
    return r[0], r[1:]


def sha(name):
    return hashlib.sha256(open(ROOT + name, "rb").read()).hexdigest()


print("== A. inventory")
for n in ["airline_economic_proxy.csv", "customer_operator_map.csv", "ticket_revenue_proxy.csv"]:
    h, d = rows(n)
    bad = [i for i, x in enumerate(d) if len(x) != len(h)]
    print(n, "data rows", len(d), "cols", len(h), "bad rows", bad, "sha", sha(n)[:12])
print("README lines", sum(1 for _ in open(ROOT + "README.md", encoding="utf-8")))

h, rate = rows("airline_economic_proxy.csv")
R = [dict(zip(h, x)) for x in rate]
ops = {r["operator"] for r in R}
print("== B. rate file: rows", len(R), "operators", len(ops), "by model", Counter(r["minor_model"] for r in R))
P = [Decimal(r["daily_airline_economic_proxy_usd"]) for r in R]
S = [Decimal(r["expected_ticket_sales_usd_per_day"]) for r in R]
print("proxy min", min(P), "max", max(P), "sum", sum(P), "sales sum", sum(S))
print("caveats", Counter(r["caveat"] for r in R))
key = {(r["operator"], r["minor_model"]): r for r in R}
print("distinct keys", len(key))

print("== C. relation P = round(0.15 S + K)")
K = {"787-8": Decimal(6000), "787-9": Decimal(7400), "787-10": Decimal(8000)}
for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN):
    ok = sum(1 for r in R if (Decimal("0.15") * Decimal(r["expected_ticket_sales_usd_per_day"]) + K[r["minor_model"]]).quantize(Decimal("0.01"), rounding=mode) == Decimal(r["daily_airline_economic_proxy_usd"]))
    print(mode, ok, "of", len(R))
ratios = [(Fraction(r["daily_airline_economic_proxy_usd"]) / Fraction(r["expected_ticket_sales_usd_per_day"]), r["operator"], r["minor_model"]) for r in R]
lo, hi = min(ratios), max(ratios)
print("proxy/sales min %.6f %s %s  max %.6f %s %s" % (float(lo[0]), lo[1], lo[2], float(hi[0]), hi[1], hi[2]))
print("sales/proxy min %.4f max %.4f" % (float(1 / hi[0]), float(1 / lo[0])))
print("distinct ratios", len({x[0] for x in ratios}))

h2, cm = rows("customer_operator_map.csv")
cmap = {c: o for c, o in cm}
print("== E. map", len(cmap), "all operators present", all(o in ops for o in cmap.values()))

h3, tk = rows("ticket_revenue_proxy.csv")
T = [dict(zip(h3, x)) for x in tk]
print("== D. ticket rows", len(T), "codes", sorted({t["customer_code"] for t in T}))
oo = Counter()
for t in T:
    oo[t["minor_model"]] += int(t["open_orders"])
print("open orders by model", dict(oo), "total", sum(oo.values()))
seat_ok = sum(1 for t in T if int(t["total_seats"]) == sum(int(t[c]) for c in ["first", "business", "premium_economy", "economy_incl_extra_legroom"]))
print("total_seats = sum classes:", seat_ok)
fares = ["fare_first_usd", "fare_business_usd", "fare_premium_economy_usd", "fare_economy_usd"]
cls = ["first", "business", "premium_economy", "economy_incl_extra_legroom"]
rpf_ok_even = rpf_ok_up = 0
maxres = Fraction(0)
fill = []
for t in T:
    full = sum(Fraction(int(t[c])) * Fraction(t[f] or "0") for c, f in zip(cls, fares))
    unr = full * Fraction(t["load_factor_pct"]) / 100
    d = Decimal(unr.numerator) / Decimal(unr.denominator)
    if d.quantize(Decimal(1), rounding=ROUND_HALF_EVEN) == Decimal(t["revenue_per_flight_usd"]):
        rpf_ok_even += 1
    if d.quantize(Decimal(1), rounding=ROUND_HALF_UP) == Decimal(t["revenue_per_flight_usd"]):
        rpf_ok_up += 1
    maxres = max(maxres, abs(unr - Fraction(t["revenue_per_flight_usd"])))
    fill.append((t, full))
print("revenue_per_flight HALF_EVEN", rpf_ok_even, "HALF_UP", rpf_ok_up, "max residual", float(maxres))
fs = {t["customer_code"]: set() for t in T}
for t in T:
    fs[t["customer_code"]].add(tuple(t[f] for f in fares))
print("fare sets per customer", {c: len(v) for c, v in fs.items()})
print("fare_confidence values", Counter(t["fare_confidence"] for t in T))

print("== F. join and coverage")
models = {"8": "787-8", "9": "787-9", "10": "787-10"}
tkey = {(t["customer_code"], models[t["minor_model"]]): t for t in T}
cov = []
for c in sorted(cmap):
    for m in ["787-8", "787-9", "787-10"]:
        r = key.get((cmap[c], m))
        t = tkey.get((c, m))
        cov.append((c, cmap[c], m, t, r))
unpriced = [(c, m) for c, o, m, t, r in cov if r is None]
print("coverage rows", len(cov), "unpriced", len(unpriced), unpriced)
ticket_unpriced = [(c, m, int(t["open_orders"])) for c, o, m, t, r in cov if r is None and t is not None]
print("unpriced with ticket row", ticket_unpriced)
uo = sum(x[2] for x in ticket_unpriced)
print("unpriced orders", uo, "of", sum(oo.values()), "share", Fraction(uo, sum(oo.values())), "%.4f" % float(Fraction(uo, sum(oo.values()))))
priced = [(c, o, m, t, r) for c, o, m, t, r in cov if r is not None and t is not None]
print("priced pairs with ticket row", len(priced), "with orders>0", sum(1 for p in priced if int(p[3]["open_orders"]) > 0))
rs = [(Fraction(p[3]["ticket_revenue_usd_per_day"]) / Fraction(p[4]["daily_airline_economic_proxy_usd"]), p[0], p[2]) for p in priced]
print("ticket/proxy min %.4f %s %s max %.4f %s %s" % (float(min(rs)[0]), min(rs)[1], min(rs)[2], float(max(rs)[0]), max(rs)[1], max(rs)[2]))


def ranks(v):
    s = sorted(range(len(v)), key=lambda i: v[i])
    rk = [0] * len(v)
    i = 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and v[s[j + 1]] == v[s[i]]:
            j += 1
        for k in range(i, j + 1):
            rk[s[k]] = Fraction(i + j + 2, 2)
        i = j + 1
    return rk


a = ranks([Fraction(p[3]["ticket_revenue_usd_per_day"]) for p in priced])
b = ranks([Fraction(p[4]["daily_airline_economic_proxy_usd"]) for p in priced])
n = len(priced)
d2 = sum((x - y) ** 2 for x, y in zip(a, b))
rho = 1 - 6 * d2 / (n * (n * n - 1))
print("spearman 26 =", rho, "%.5f" % float(rho))

# rate rows without ticket data
mapped_ops = set(cmap.values())
no_seat = [r for r in R if r["operator"] not in mapped_ops]
print("rate rows without seat data", len(no_seat), "operators", len({r['operator'] for r in no_seat}))
print("rate rows of mapped operators", sum(1 for r in R if r["operator"] in mapped_ops))

print("== Illustration: one aircraft per priced open order, one day late")
tot_p = tot_t = tot_s = Fraction(0)
cnt = 0
for c, o, m, t, r in priced:
    q = int(t["open_orders"])
    cnt += q
    tot_p += q * Fraction(r["daily_airline_economic_proxy_usd"])
    tot_t += q * Fraction(t["ticket_revenue_usd_per_day"])
    tot_s += q * Fraction(r["expected_ticket_sales_usd_per_day"])
D = lambda f: (Decimal(f.numerator) / Decimal(f.denominator)).quantize(Decimal("0.01"))
print("orders", cnt, "proxy", D(tot_p), "mean", D(tot_p / cnt), "ticket", D(tot_t), "x%.4f" % float(tot_t / tot_p), "sales", D(tot_s), "x%.4f" % float(tot_s / tot_p))
extra = sum(int(tkey[(c, m)]["open_orders"]) * Fraction(tkey[(c, m)]["ticket_revenue_usd_per_day"]) for c, m, _ in ticket_unpriced)
print("ticket incl QR/TK 787-10", D(tot_t + extra), "orders", cnt + uo)
for c, m, _ in ticket_unpriced:
    print("  ", c, m, "ticket_revenue_usd_per_day", tkey[(c, m)]["ticket_revenue_usd_per_day"])

print("== Per-fill variants over 26 priced pairs")
fillmap = {(t["customer_code"], models[t["minor_model"]]): full for t, full in fill}
rpf = [(Fraction(p[3]["revenue_per_flight_usd"]), Fraction(p[3]["revenue_per_flight_usd"]) / Fraction(p[4]["daily_airline_economic_proxy_usd"]), p[0], p[2]) for p in priced]
print("revenue_per_flight min", min(x[0] for x in rpf), "max", max(x[0] for x in rpf))
mn = min(rpf, key=lambda x: x[1]); mx = max(rpf, key=lambda x: x[1])
print("rpf/proxy min %.4f %s %s max %.4f %s %s" % (float(mn[1]), mn[2], mn[3], float(mx[1]), mx[2], mx[3]))
fl = [(fillmap[(p[0], p[2])], fillmap[(p[0], p[2])] / Fraction(p[4]["daily_airline_economic_proxy_usd"]), p[0], p[2]) for p in priced]
print("full-load fill min", min(x[0] for x in fl), "max", max(x[0] for x in fl))
mn = min(fl, key=lambda x: x[1]); mx = max(fl, key=lambda x: x[1])
print("fill/proxy min %.4f %s %s max %.4f %s %s" % (float(mn[1]), mn[2], mn[3], float(mx[1]), mx[2], mx[3]))
allfill = [full for t, full in fill]
print("full-load fill over all 28 rows min", min(allfill), "max", max(allfill))
allrpf = [int(t["revenue_per_flight_usd"]) for t in T]
print("revenue_per_flight over all 28 rows min", min(allrpf), "max", max(allrpf))

print("== Full table (36 coverage rows)")
print("| code | airline | model | seats | open orders | rate | expected sales/day |")
for c, o, m, t, r in cov:
    seats = t["total_seats"] if t else "no row"
    oord = t["open_orders"] if t else "no row"
    rt = r["daily_airline_economic_proxy_usd"] if r else "UNPRICED"
    es = r["expected_ticket_sales_usd_per_day"] if r else "—"
    print(f"| {c} | {o} | {m} | {seats} | {oord} | {rt} | {es} |")
