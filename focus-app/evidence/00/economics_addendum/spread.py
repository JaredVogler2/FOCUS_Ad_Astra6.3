"""Recompute the X-23 rate spreads (Fraction)."""
import csv
from fractions import Fraction
import os
R=os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","..","..","..","fixtures","economics")+os.sep
rate={(r["operator"],r["minor_model"]):Fraction(r["daily_airline_economic_proxy_usd"]) for r in csv.DictReader(open(R+"airline_economic_proxy.csv",encoding="utf-8",newline=""))}
cmap={r["CustomerCode"]:r["RateCustomer"] for r in csv.DictReader(open(R+"customer_operator_map.csv",encoding="utf-8",newline=""))}
T=list(csv.DictReader(open(R+"ticket_revenue_proxy.csv",encoding="utf-8",newline="")))
p26=[rate[(cmap[t["customer_code"]],"787-"+t["minor_model"])] for t in T if (cmap[t["customer_code"]],"787-"+t["minor_model"]) in rate]
p17=[rate[(cmap[t["customer_code"]],"787-"+t["minor_model"])] for t in T if (cmap[t["customer_code"]],"787-"+t["minor_model"]) in rate and int(t["open_orders"])>0]
print(len(p26),"%.4f"%float(max(p26)/min(p26)),len(p17),"%.4f"%float(max(p17)/min(p17)),float(min(p17)),"table %.4f"%float(max(rate.values())/min(rate.values())))
