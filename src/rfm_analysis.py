"""Module 8.1: RFM customer segmentation (read-only on the database).

Uses the Module 8.0 methodology from src/rfm_profile.py (imported, not changed):
cutoff, scope query, 24-hour anchored purchase occasions and quintile scoring.

Scope      revenue orders purchased on or before the Module 8.0 cutoff (2018-08-21 23:59:59),
           excluding the 8 revenue orders with no order_items
Customer   customer_unique_id
Recency    DATE(cutoff) - DATE(last purchase), in days
Frequency  24-hour anchored purchase occasions; F score = min(occasions, 5)
Monetary   SUM(items_total): item price only, no freight
Scores     R and M: Module 8.0 quintile scoring (5 = best)

Final segments
  Champions          F>=2, R 4-5
  Loyal Customers    F>=2, R 3
  At Risk            F>=2, R 1-2
  New Customers      F=1,  R 5
  Promising          F=1,  R 4
  About to Sleep     F=1,  R 3
  Lapsed High-Value  F=1,  R 1-2, M 5
  Hibernating        F=1,  R 1-2, M 1-4

Comparisons with Modules 5-7 show association only, not cause.

Database access is SELECT only. Writes only:
  reports/results/module8_rfm_analysis.txt
  data/processed/rfm_customers.csv   (only if Git ignores the path)
Refuses to overwrite either file unless --overwrite is given.

Run from the project root:
    venv\\Scripts\\python.exe src\\rfm_analysis.py [--overwrite]
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import math
import subprocess
import sys
import traceback
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

ROOT = Path(__file__).resolve().parents[1]
PROFILE_PY = ROOT / "src" / "rfm_profile.py"
PROFILE_TXT = ROOT / "reports" / "results" / "module8_rfm_profile.txt"
OUT = ROOT / "reports" / "results" / "module8_rfm_analysis.txt"
CSV = ROOT / "data" / "processed" / "rfm_customers.csv"
BACKTEST_DAYS = 180

# Module 8.0 / earlier-module reference figures
P_ORDERS, P_CUSTOMERS, P_ITEMS, P_OCCASIONS = 97515, 94326, 13418106.05, 96554
P_NOITEM = 8
P_REPEAT = 2016
P_SEGMENTS = {"Champions": 1063, "Loyal Customers": 387, "At Risk": 566,
              "New Customers": 18299, "Promising": 18285, "About to Sleep": 18623}
P_PROV_LAPSED, P_PROV_HIBERNATING = 14123, 22980   # Module 8.0 provisional (Lapsed = M4-5)
P_TOP20 = 56.7
M5_R1_1DAY = 2040
PRE2017_ALL, PRE2017_SCOPE = 283, 280
M7_LATE_PCT, M7_AVG_SCORE = 6.8, 4.16

SEGMENTS = ["Champions", "Loyal Customers", "At Risk", "New Customers", "Promising",
            "About to Sleep", "Lapsed High-Value", "Hibernating"]
SHORT = dict(zip(SEGMENTS, ["CH", "LO", "AR", "NC", "PR", "AS", "LH", "HI"]))
RULE_TEXT = {"Champions": "F>=2, R4-5", "Loyal Customers": "F>=2, R3", "At Risk": "F>=2, R1-2",
             "New Customers": "F1, R5", "Promising": "F1, R4", "About to Sleep": "F1, R3",
             "Lapsed High-Value": "F1, R1-2, M5", "Hibernating": "F1, R1-2, M1-4"}
ACTIONS = {"Champions": "Rewards, referrals, early access",
           "Loyal Customers": "Personalised recommendations",
           "At Risk": "Win-back campaign for lapsed repeat buyers",
           "New Customers": "Onboarding; push toward a second order",
           "Promising": "Second-purchase incentive",
           "About to Sleep": "Low-cost reminder",
           "Lapsed High-Value": "Targeted, category-specific win-back",
           "Hibernating": "Low priority; generic campaigns only"}

NEED = {
    "orders": {"order_id", "customer_id", "order_status", "order_purchase_timestamp", "is_revenue_order",
               "items_total", "order_delivered_customer_date", "order_estimated_delivery_date"},
    "customers": {"customer_id", "customer_unique_id", "customer_state"},
    "order_items": {"order_id", "price"},
    "order_reviews": {"order_id", "review_score", "is_latest_review"},
    "order_payments": {"order_id", "payment_type", "payment_installments", "flag_zero_value"},
}
ORDER_COLS = {"order_id", "cust", "ts", "status", "items_total"}
SQL_EXTRA = """
SELECT o.order_id, c.customer_state AS state,
       o.order_delivered_customer_date AS delivered,
       o.order_estimated_delivery_date AS estimated
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
WHERE o.is_revenue_order
"""
SQL_ITEMS = "SELECT order_id, SUM(price) AS price_sum, COUNT(*) AS n_items FROM order_items GROUP BY order_id"
SQL_REVIEWS = "SELECT order_id, review_score FROM order_reviews WHERE is_latest_review"
SQL_PAYMENTS = "SELECT order_id, payment_type, payment_installments, flag_zero_value FROM order_payments"
PATTERNS = {"credit_card": "credit card only", "boleto": "boleto only", "debit_card": "debit card only",
            "voucher": "voucher only", "credit_card+voucher": "credit card + voucher"}
SAFE_CALLS = {"set_option", "filterwarnings", "simplefilter", "insert", "append", "reconfigure", "load_dotenv"}

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)

rp = None
WRITE_REPORT = False
lines: list[str] = []
checks: list[tuple[str, bool]] = []
key: list[str] = []


class Stop(Exception):
    pass


def say(s: object = "") -> None:
    print(s)
    lines.append(str(s))


def show(df: pd.DataFrame) -> None:
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].round(2)
    say(df.to_string())


def check(label: str, ok) -> None:
    checks.append((label, bool(ok)))


def close(a, b, tol: float = 0.005) -> bool:
    return abs(float(a) - float(b)) < tol


def num(s: pd.Series) -> pd.Series:
    return s.map(lambda v: np.nan if pd.isna(v) else float(v)).astype(float)


def sha(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (100 * (c - h), 100 * (c + h))


def short(ids) -> list[str]:
    return [str(x)[:8] for x in ids]


def import_side_effects(path: Path) -> list[str]:
    """Top-level statements in rfm_profile.py that could run analysis on import."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    bad = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            runs = [n for n in ast.walk(node) if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name) and n.func.id in ("main", "run")]
            if not runs:
                continue
        elif isinstance(node, ast.Expr):
            v = node.value
            if isinstance(v, ast.Constant):
                continue
            if isinstance(v, ast.Call):
                f = v.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if name in SAFE_CALLS:
                    continue
        elif isinstance(node, ast.If) and any(isinstance(n, ast.Name) and n.id == "__name__"
                                              for n in ast.walk(node.test)):
            continue
        bad.append(f"line {node.lineno}: {type(node).__name__}")
    return bad


def git_rc(*args: str) -> int:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True).returncode
    except OSError:
        return -1


def rule_masks(t: pd.DataFrame) -> dict:
    rep, r, m = t["f_score"] >= 2, t["r_score"], t["m_score"]
    one = ~rep
    return {
        "Champions": rep & (r >= 4),
        "Loyal Customers": rep & (r == 3),
        "At Risk": rep & (r <= 2),
        "New Customers": one & (r == 5),
        "Promising": one & (r == 4),
        "About to Sleep": one & (r == 3),
        "Lapsed High-Value": one & (r <= 2) & (m == 5),
        "Hibernating": one & (r <= 2) & (m <= 4),
    }


def build(scope: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """One row per customer: measures, scores and final segment as of a date."""
    g = scope.groupby("cust")
    t = pd.DataFrame({
        "orders": g["order_id"].nunique(),
        "first_purchase": g["ts"].min(),
        "last_purchase": g["ts"].max(),
        "monetary": g["items_total"].sum(),
    }).sort_index()
    t["occasions"] = rp.occasions(scope).reindex(t.index).astype(int)
    t["recency"] = (as_of.normalize() - t["last_purchase"].dt.normalize()).dt.days.astype(int)
    t["tenure"] = (as_of.normalize() - t["first_purchase"].dt.normalize()).dt.days.astype(int)
    t["r_score"] = np.asarray(rp.score(-t["recency"])).astype(int)
    t["f_score"] = t["occasions"].clip(upper=5).astype(int)
    t["m_score"] = np.asarray(rp.score(t["monetary"].round(2))).astype(int)
    masks = rule_masks(t)
    t["segment"] = np.select(list(masks.values()), list(masks.keys()), default="UNASSIGNED")
    return t


def profile(df: pd.DataFrame, total: float) -> pd.DataFrame:
    def agg(g):
        return pd.DataFrame({
            "customers": g.size(),
            "pct_cust": 100 * g.size() / len(df),
            "revenue": g["monetary"].sum(),
            "pct_rev": 100 * g["monetary"].sum() / total,
            "rec_mean": g["recency"].mean(),
            "rec_med": g["recency"].median(),
            "occ_mean": g["occasions"].mean(),
            "occ_med": g["occasions"].median(),
            "ord_mean": g["orders"].mean(),
            "mon_mean": g["monetary"].mean(),
            "mon_med": g["monetary"].median(),
            "aov": g["monetary"].sum() / g["orders"].sum(),
        })
    out = pd.concat([agg(df.groupby("segment")).reindex(SEGMENTS), agg(df.assign(_a="ALL").groupby("_a"))])
    out["rev_index"] = out["pct_rev"] / out["pct_cust"]
    return out


def ranges(df: pd.DataFrame, sc: str, col: str) -> pd.DataFrame:
    g = df.groupby(sc)[col]
    return pd.DataFrame({"customers": g.size(), "pct": 100 * g.size() / len(df),
                         f"{col}_min": g.min(), f"{col}_max": g.max()}).sort_index(ascending=False)


def main(overwrite: bool) -> int:
    global rp, WRITE_REPORT
    existing = [p.relative_to(ROOT).as_posix() for p in (OUT, CSV) if p.exists()]
    if existing and not overwrite:
        raise Stop(f"output already exists: {existing}. Rerun with --overwrite to replace.")
    WRITE_REPORT = True

    bad = import_side_effects(PROFILE_PY)
    if bad:
        raise Stop(f"importing rfm_profile.py could run code at top level: {bad}")
    before = sha(PROFILE_TXT)
    import rfm_profile as _rp
    rp = _rp
    miss = [n for n in ("CUTOFF", "SQL_ORDERS", "occasions", "score") if not hasattr(rp, n)]
    if miss:
        raise Stop(f"rfm_profile.py lacks: {miss}")
    check("importing rfm_profile left module8_rfm_profile.txt unchanged", sha(PROFILE_TXT) == before)
    cutoff = pd.Timestamp(rp.CUTOFF)
    snapshot = cutoff - pd.Timedelta(days=BACKTEST_DAYS)

    with get_engine().connect() as conn:
        cols = pd.read_sql(text("SELECT LOWER(table_name) AS t, LOWER(column_name) AS c "
                                "FROM information_schema.columns WHERE table_schema = DATABASE()"), conn)
        have = cols.groupby("t")["c"].apply(set).to_dict()
        lacks = {k: sorted(v - have.get(k, set())) for k, v in NEED.items()}
        core = {k: v for k, v in lacks.items() if v and k in ("orders", "customers", "order_items")}
        if core:
            raise Stop(f"missing tables or columns: {core}")
        has_rv, has_pay = not lacks["order_reviews"], not lacks["order_payments"]
        o = pd.read_sql(text(rp.SQL_ORDERS), conn)
        ex = pd.read_sql(text(SQL_EXTRA), conn)
        items = pd.read_sql(text(SQL_ITEMS), conn)
        rv = pd.read_sql(text(SQL_REVIEWS), conn) if has_rv else None
        pay = pd.read_sql(text(SQL_PAYMENTS), conn) if has_pay else None

    if ORDER_COLS - set(o.columns):
        raise Stop(f"rfm_profile.SQL_ORDERS lacks columns {sorted(ORDER_COLS - set(o.columns))}; has {list(o.columns)}")
    o["ts"] = pd.to_datetime(o["ts"])
    o["items_total"] = num(o["items_total"])
    items["price_sum"] = num(items["price_sum"])
    for c in ("delivered", "estimated"):
        ex[c] = pd.to_datetime(ex[c], errors="coerce")
    scope = o[(o["ts"] <= cutoff) & o["items_total"].notna()].copy()

    say(f"MODULE 8.1 - RFM SEGMENTATION  ({datetime.now():%Y-%m-%d %H:%M:%S})")
    say(f"Cutoff {cutoff} | backtest snapshot {snapshot} ({BACKTEST_DAYS} days earlier) | occasions anchored at 24 hours")

    # ---------- 1. scope ----------
    t = build(scope, cutoff)
    total = float(t["monetary"].sum())
    say("\n== 1. Scope (Module 8.0 methodology) ==")
    say(f"Revenue orders loaded {len(o):,} | after cutoff {int((o['ts'] > cutoff).sum()):,} "
        f"| without items {int(o['items_total'].isna().sum()):,}")
    say(f"In scope: customers {len(t):,} | orders {len(scope):,} | occasions {int(t['occasions'].sum()):,} "
        f"| item revenue {total:,.2f}")
    check("revenue orders: one row per order_id", o["order_id"].is_unique)
    check(f"in-scope orders = {P_ORDERS:,} (Module 8.0)", len(scope) == P_ORDERS)
    check(f"in-scope customers = {P_CUSTOMERS:,} (Module 8.0)", len(t) == P_CUSTOMERS)
    check(f"in-scope item revenue = {P_ITEMS:,.2f} (Module 8.0)", close(total, P_ITEMS))
    check(f"in-scope occasions = {P_OCCASIONS:,} (Module 8.0)", int(t["occasions"].sum()) == P_OCCASIONS)
    check(f"revenue orders without items = {P_NOITEM}", int(o["items_total"].isna().sum()) == P_NOITEM)
    rec = scope[["order_id", "items_total"]].merge(items, on="order_id", how="left", validate="one_to_one")
    check("every in-scope order has order_items rows", rec["price_sum"].notna().all())
    check("items_total = SUM(order_items.price) for every in-scope order",
          (rec["items_total"] - rec["price_sum"]).abs().max() < 0.005)
    check("revenue: SUM(order_items.price) over in-scope orders = customer monetary total",
          close(rec["price_sum"].sum(), total, 0.5))
    check("no-item orders have no order_items rows",
          not o.loc[o["items_total"].isna(), "order_id"].isin(items["order_id"]).any())

    # ---------- 2. reconciliation: repeat customers ----------
    say("\n== 2. Reconciliation 1: repeat customers, Module 5 R1 (all data) -> RFM scope ==")
    occ_all = rp.occasions(o)
    occ_cut = rp.occasions(o[o["ts"] <= cutoff]).reindex(occ_all.index, fill_value=0)
    occ_scope = t["occasions"].reindex(occ_all.index, fill_value=0)
    rep_all, rep_cut, rep_scope = occ_all >= 2, occ_cut >= 2, occ_scope >= 2
    lost_cut, lost_noi = rep_all & ~rep_cut, rep_cut & ~rep_scope
    n_all, n_cut, n_noi, n_sc = int(rep_all.sum()), int(lost_cut.sum()), int(lost_noi.sum()), int(rep_scope.sum())
    show(pd.DataFrame({"repeat_customers": [n_all, -n_cut, -n_noi, n_sc]},
                      index=["all revenue orders (Module 5 R1 '1day')",
                             "minus: 2nd occasion only after the cutoff",
                             "minus: an occasion made only of no-item orders",
                             "= RFM scope (F>=2)"]))
    lost = occ_all.index[(lost_cut | lost_noi).to_numpy()]
    n_orders = o.groupby("cust").size()
    after_n = o[o["ts"] > cutoff].groupby("cust").size()
    noi_n = o[o["items_total"].isna()].groupby("cust").size()
    det = pd.DataFrame({
        "reason": np.where(lost_cut.reindex(lost).to_numpy(), "after cutoff", "no-item order"),
        "orders_all": n_orders.reindex(lost).values,
        "orders_after_cutoff": after_n.reindex(lost, fill_value=0).values,
        "no_item_orders": noi_n.reindex(lost, fill_value=0).values,
        "occasions_all": occ_all.reindex(lost).values,
        "occasions_scope": occ_scope.reindex(lost).values,
        "in_scope": lost.isin(t.index),
    }, index=pd.Index(short(lost), name="customer"))
    say("Customers who lose repeat status:")
    show(det.sort_values(["reason", "orders_all"]))
    both = set(o.loc[o["ts"] <= cutoff, "cust"]) & set(o.loc[o["ts"] > cutoff, "cust"])
    say(f"Customers with orders on both sides of the cutoff: {len(both):,}")
    key.append(f"Repeat bridge: {n_all:,} (Module 5 R1) - {n_cut} second occasion after cutoff - "
               f"{n_noi} no-item occasion = {n_sc:,} (RFM F>=2); {int(det['in_scope'].sum())} of the "
               f"{len(det)} stay in scope as one-time customers")
    check(f"all-data repeat customers = {M5_R1_1DAY:,} (Module 5 R1 1day)", n_all == M5_R1_1DAY)
    check(f"RFM-scope repeat customers = {P_REPEAT:,} (Module 8.0)", n_sc == P_REPEAT == int((t["f_score"] >= 2).sum()))
    check("no customer gains repeat status when orders are removed",
          int((rep_cut & ~rep_all).sum()) == 0 and int((rep_scope & ~rep_cut).sum()) == 0)
    check("repeat bridge adds up", n_all - n_cut - n_noi == n_sc)
    check(f"bridge explains the full gap of {M5_R1_1DAY - P_REPEAT}", n_cut + n_noi == M5_R1_1DAY - P_REPEAT)

    # ---------- 3. reconciliation: pre-2017 customers ----------
    say("\n== 3. Reconciliation 2: customers whose purchases are all before 2017 ==")
    ni = o[o["items_total"].isna()]
    sc_n = scope.groupby("cust").size()
    say("Revenue orders without items:")
    show(pd.DataFrame({"customer": short(ni["cust"]), "status": ni["status"].values,
                       "purchased": ni["ts"].dt.date.values,
                       "other_in_scope_orders": ni["cust"].map(sc_n).fillna(0).astype(int).values,
                       "customer_in_scope": ni["cust"].isin(t.index).values},
                      index=pd.Index(short(ni["order_id"]), name="order")))
    y17 = pd.Timestamp("2017-01-01")
    last_all = o.groupby("cust")["ts"].max()
    pre_all = last_all < y17
    pre_sc = (t["last_purchase"] < y17).reindex(last_all.index, fill_value=False)
    dropped, gained = pre_all & ~pre_sc, pre_sc & ~pre_all
    nd, ng = int(dropped.sum()), int(gained.sum())
    show(pd.DataFrame({"customers": [int(pre_all.sum()), -nd, ng, int(pre_sc.sum())]},
                      index=["pre-2017 only, all revenue orders", "minus: dropped from scope",
                             "plus: pre-2017 only after later orders removed", "= pre-2017 only, RFM scope"]))
    aff = last_all.index[(dropped | gained).to_numpy()]
    if len(aff):
        say("Customers affected:")
        show(pd.DataFrame({
            "change": np.where(dropped.reindex(aff).to_numpy(), "dropped", "gained"),
            "in_scope": aff.isin(t.index),
            "orders_all": n_orders.reindex(aff).values,
            "no_item_orders": noi_n.reindex(aff, fill_value=0).values,
            "orders_after_cutoff": after_n.reindex(aff, fill_value=0).values,
            "last_purchase_all": last_all.reindex(aff).dt.date.values,
        }, index=pd.Index(short(aff), name="customer")))
    key.append(f"Pre-2017 bridge: {int(pre_all.sum())} - {nd} dropped + {ng} gained = {int(pre_sc.sum())}")
    check(f"pre-2017-only customers, all revenue orders = {PRE2017_ALL}", int(pre_all.sum()) == PRE2017_ALL)
    check(f"pre-2017-only customers, RFM scope = {PRE2017_SCOPE} (Module 8.0)", int(pre_sc.sum()) == PRE2017_SCOPE)
    check("pre-2017 bridge adds up", int(pre_all.sum()) - nd + ng == int(pre_sc.sum()))
    check("every dropped pre-2017 customer is outside the RFM scope",
          not last_all.index[dropped.to_numpy()].isin(t.index).any())

    # ---------- 4. final segments ----------
    say("\n== 4. Final segments ==")
    masks = rule_masks(t)
    counts = t["segment"].value_counts()
    show(pd.DataFrame({"rule": [RULE_TEXT[s] for s in SEGMENTS],
                       "customers": [int(counts.get(s, 0)) for s in SEGMENTS],
                       "action": [ACTIONS[s] for s in SEGMENTS]}, index=pd.Index(SEGMENTS, name="segment")))
    low1 = (t["f_score"] == 1) & (t["r_score"] <= 2)
    moved = int((low1 & (t["m_score"] == 4)).sum())
    say(f"Moved from provisional Lapsed High-Value (M4) to Hibernating: {moved:,}")
    check(f"provisional Lapsed High-Value (F1, R1-2, M4-5) = {P_PROV_LAPSED:,} (Module 8.0)",
          int((low1 & (t["m_score"] >= 4)).sum()) == P_PROV_LAPSED)
    check(f"provisional Hibernating (F1, R1-2, M1-3) = {P_PROV_HIBERNATING:,} (Module 8.0)",
          int((low1 & (t["m_score"] <= 3)).sum()) == P_PROV_HIBERNATING)
    check("every customer assigned a segment", (t["segment"] != "UNASSIGNED").all())
    check("every customer meets exactly one rule", (sum(m.astype(int) for m in masks.values()) == 1).all())
    check("segment label matches its rule", all((t.loc[m, "segment"] == s).all() for s, m in masks.items()))
    check("segment totals = customers", int(counts.sum()) == len(t))
    for s, n in P_SEGMENTS.items():
        check(f"{s} = {n:,} (Module 8.0)", int(counts.get(s, 0)) == n)
    check("Lapsed High-Value + Hibernating = Module 8.0 total",
          int(counts.get("Lapsed High-Value", 0) + counts.get("Hibernating", 0)) == P_PROV_LAPSED + P_PROV_HIBERNATING)
    check("Lapsed High-Value = provisional minus moved M4", int(counts.get("Lapsed High-Value", 0)) == P_PROV_LAPSED - moved)

    # ---------- 5. profiles ----------
    say("\n== 5. Segment profiles (recency days, occasions, orders, item spend) ==")
    prof = profile(t, total)
    show(prof)
    say("rev_index = % of revenue / % of customers (1.0 = average)")
    say("-- Repeat vs one-time")
    gg = t.groupby(np.where(t["f_score"] >= 2, "repeat (F>=2)", "one-time (F1)"))
    show(pd.DataFrame({"customers": gg.size(), "pct_cust": 100 * gg.size() / len(t),
                       "pct_rev": 100 * gg["monetary"].sum() / total, "mon_mean": gg["monetary"].mean(),
                       "aov": gg["monetary"].sum() / gg["orders"].sum()}))
    check("segment revenue adds up to in-scope item revenue", close(prof.loc[SEGMENTS, "revenue"].sum(), total))
    for s in SEGMENTS:
        key.append(f"{s:<18} {int(prof.loc[s, 'customers']):>6,} customers ({prof.loc[s, 'pct_cust']:.1f}%) "
                   f"| {prof.loc[s, 'pct_rev']:.1f}% revenue | median recency {prof.loc[s, 'rec_med']:.0f} d "
                   f"| median spend {prof.loc[s, 'mon_med']:.2f}")

    # ---------- 6. concentration ----------
    say("\n== 6. Value concentration ==")
    cum = t["monetary"].sort_values(ascending=False).cumsum() / total * 100
    conc = {f"top {int(p * 100)}%": cum.iloc[math.ceil(p * len(t)) - 1] for p in (0.01, 0.05, 0.10, 0.20, 0.50)}
    show(pd.DataFrame({"pct_revenue": conc}))
    check(f"top 20% of customers = {P_TOP20}% of revenue (Module 8.0)", round(conc["top 20%"], 1) == P_TOP20)
    f1 = t[t["f_score"] == 1]
    say("-- One-time customers: count by R (rows) x M (columns)")
    show(pd.crosstab(f1["r_score"], f1["m_score"]).sort_index(ascending=False))
    say("-- One-time customers: % of total revenue by R x M")
    show((pd.crosstab(f1["r_score"], f1["m_score"], values=f1["monetary"], aggfunc="sum") / total * 100)
         .sort_index(ascending=False))

    # ---------- 7. main scope vs delivered-only ----------
    say("\n== 7. Main scope vs delivered-only (delivered orders only, R and M re-scored) ==")
    ds = scope[scope["status"] == "delivered"]
    d = build(ds, cutoff)
    dtot = float(d["monetary"].sum())
    show(pd.DataFrame({"main": [len(scope), len(t), int((t["f_score"] >= 2).sum()), total],
                       "delivered_only": [len(ds), len(d), int((d["f_score"] >= 2).sum()), dtot]},
                      index=["orders", "customers", "repeat customers", "item revenue"]))
    dc = d["segment"].value_counts()
    cmp = pd.DataFrame({"main": [int(counts.get(s, 0)) for s in SEGMENTS],
                        "delivered": [int(dc.get(s, 0)) for s in SEGMENTS]}, index=SEGMENTS)
    cmp["main_pct"] = 100 * cmp["main"] / len(t)
    cmp["deliv_pct"] = 100 * cmp["delivered"] / len(d)
    cmp["diff_pp"] = cmp["deliv_pct"] - cmp["main_pct"]
    dp = profile(d, dtot)
    cmp["main_pct_rev"] = prof.loc[SEGMENTS, "pct_rev"].values
    cmp["deliv_pct_rev"] = dp.loc[SEGMENTS, "pct_rev"].values
    show(cmp)
    nod = "(no delivered order)"
    tr = pd.crosstab(t["segment"], d["segment"].reindex(t.index).fillna(nod))
    tr = tr.reindex(index=SEGMENTS, columns=SEGMENTS + [nod], fill_value=0).rename(columns=SHORT)
    say("-- Movement: main segment (rows) -> delivered-only segment (columns)")
    show(tr)
    same = float((d["segment"] == t["segment"].reindex(d.index)).mean() * 100)
    say(f"Customers with no delivered order: {len(t) - len(d):,} | same segment in both: {same:.1f}% "
        f"of delivered-only customers")
    say("-- Delivered-only profiles")
    show(dp)
    key.append(f"Delivered-only: {len(d):,} customers, {same:.1f}% keep the same segment")
    check("delivered-only customers are a subset of main scope", d.index.isin(t.index).all())
    check("delivered-only occasions <= main occasions", (d["occasions"] <= t["occasions"].reindex(d.index)).all())
    check("delivered-only spend <= main spend", (d["monetary"] <= t["monetary"].reindex(d.index) + 0.005).all())
    check("delivered-only: every customer one segment", (d["segment"] != "UNASSIGNED").all()
          and int(dc.sum()) == len(d))
    check("movement table adds up to main customers", int(tr.values.sum()) == len(t))

    # ---------- 8. Module 7 ----------
    say("\n== 8. Module 7 comparison: last in-scope order (association only) ==")
    last = (scope.sort_values(["cust", "ts", "order_id"]).groupby("cust").tail(1)[["cust", "order_id", "status", "ts"]])
    check("orders table attributes: one row per order", ex["order_id"].is_unique)
    last = last.merge(ex, on="order_id", how="left", validate="one_to_one").set_index("cust")
    check("one last order per customer", last.index.is_unique and len(last) == len(t))
    check("last order date = last purchase", (last["ts"].reindex(t.index) == t["last_purchase"]).all())
    if has_rv:
        rv["review_score"] = num(rv["review_score"])
        check("latest reviews: at most one per order (max used otherwise)", rv["order_id"].is_unique)
        last["review_score"] = last["order_id"].map(rv.groupby("order_id")["review_score"].max())
    else:
        say("order_reviews columns missing: review comparison skipped")
        last["review_score"] = np.nan
    timed = last["status"].eq("delivered") & last["delivered"].notna() & last["estimated"].notna()
    late = (last["delivered"].dt.normalize() > last["estimated"].dt.normalize()).astype(float).where(timed)
    t["state"] = last["state"].reindex(t.index)
    t["last_order_id"] = last["order_id"].reindex(t.index)
    t["last_order_status"] = last["status"].reindex(t.index)
    t["last_order_late"] = late.reindex(t.index)
    t["last_order_review_score"] = last["review_score"].reindex(t.index)
    tx = t.assign(is_deliv=(t["last_order_status"] == "delivered").astype(float),
                  has_rev=t["last_order_review_score"].notna().astype(float),
                  low=(t["last_order_review_score"] <= 2).astype(float).where(t["last_order_review_score"].notna()))

    def experience(df, by):
        g2 = df.groupby(by)
        return pd.DataFrame({"customers": g2.size(), "delivered_pct": 100 * g2["is_deliv"].mean(),
                             "late_pct": 100 * g2["last_order_late"].mean(),
                             "reviewed_pct": 100 * g2["has_rev"].mean(),
                             "avg_review": g2["last_order_review_score"].mean(),
                             "low_review_pct": 100 * g2["low"].mean()})

    show(pd.concat([experience(tx, "segment").reindex(SEGMENTS), experience(tx.assign(_a="ALL"), "_a")]))
    say(f"(Module 7 reference, delivered orders, no cutoff: late {M7_LATE_PCT}% | avg score {M7_AVG_SCORE})")
    say("-- Segment mix in the 10 largest states (% of each state's customers)")
    cnt = t["state"].value_counts()
    top = cnt.index[:10]
    mix = (pd.crosstab(t["state"], t["segment"], normalize="index") * 100).reindex(columns=SEGMENTS, fill_value=0)
    mix = mix.loc[top].rename(columns=SHORT)
    mix.insert(0, "customers", cnt[top])
    mix["pct_M5"] = (t.groupby("state")["m_score"].apply(lambda s: (s == 5).mean()) * 100)[top]
    mix["mon_mean"] = t.groupby("state")["monetary"].mean()[top]
    show(mix)
    say("Legend: " + ", ".join(f"{v} = {k}" for k, v in SHORT.items()))
    check("every customer has a state", t["state"].notna().all())

    # ---------- 9. Module 6 ----------
    say("\n== 9. Module 6 comparison: payment pattern per order (simplified; association only) ==")
    if has_pay:
        pay["payment_installments"] = num(pay["payment_installments"])
        p = pay[num(pay["flag_zero_value"]).fillna(0).astype(int) != 1]
        types = p.groupby("order_id")["payment_type"].agg(lambda s: "+".join(sorted(set(s))))
        op = (pd.DataFrame({"pattern": types.map(PATTERNS).fillna("other mix"),
                            "cc_inst": p[p["payment_type"] == "credit_card"].groupby("order_id")["payment_installments"].max()})
              .rename_axis("order_id").reset_index())
        po = scope[["order_id", "cust"]].merge(op, on="order_id", how="left", validate="one_to_one")
        po["pattern"] = po["pattern"].fillna("no non-zero payment rows")
        po["segment"] = po["cust"].map(t["segment"])
        show(po["pattern"].value_counts().to_frame("in_scope_orders"))
        pat = (pd.crosstab(po["segment"], po["pattern"], normalize="index") * 100).reindex(SEGMENTS)
        cc = po[po["pattern"] == "credit card only"].groupby("segment")["cc_inst"]
        pat["cc_avg_inst"] = cc.mean()
        pat["cc_2plus_pct"] = cc.apply(lambda s: (s >= 2).mean() * 100)
        show(pat)
        say("(% of each segment's orders. Zero-value payments excluded, as in DQ-16. Module 6 has the full analysis.)")
        check("every in-scope order has exactly one payment pattern", len(po) == len(scope) and po["order_id"].is_unique)
    else:
        say("order_payments columns missing: payment comparison skipped")

    # ---------- 10. Module 5 backtest ----------
    say(f"\n== 10. Module 5 comparison: backtest (scored at {snapshot.date()}, "
        f"return on a new occasion in the next {BACKTEST_DAYS} days) ==")
    hist = scope[scope["ts"] <= snapshot]
    b = build(hist, snapshot)
    occ_now = t["occasions"].reindex(b.index)
    b["returned"] = occ_now > b["occasions"]
    b["window_rev"] = scope[scope["ts"] > snapshot].groupby("cust")["items_total"].sum().reindex(b.index, fill_value=0.0)
    say(f"Customers at snapshot: {len(b):,} | returned: {int(b['returned'].sum()):,} ({100 * b['returned'].mean():.2f}%)")
    say("R score ranges at the snapshot:")
    show(ranges(b, "r_score", "recency"))
    rows = []
    for s in SEGMENTS + ["ALL"]:
        sub = b if s == "ALL" else b[b["segment"] == s]
        k, n = int(sub["returned"].sum()), len(sub)
        lo, hi = wilson(k, n)
        rows.append({"segment": s, "customers": n, "returned": k, "return_pct": 100 * k / n if n else np.nan,
                     "ci_low": lo, "ci_high": hi, "avg_window_rev": sub["window_rev"].mean() if n else np.nan})
    bt = pd.DataFrame(rows).set_index("segment")
    show(bt)
    order = bt.drop(index="ALL").sort_values("return_pct", ascending=False).index.tolist()
    say("Segments by return rate: " + " > ".join(order))
    say("(Module 5 counts from each customer's first purchase, so rates are not directly comparable.)")
    key.append("Backtest return rate order: " + " > ".join(f"{s} {bt.loc[s, 'return_pct']:.1f}%" for s in order))
    check(f"backtest window = {BACKTEST_DAYS} days", (cutoff - snapshot) == pd.Timedelta(days=BACKTEST_DAYS))
    check("backtest history ends at the snapshot", hist["ts"].max() <= snapshot)
    check("backtest customers all in RFM scope", b.index.isin(t.index).all())
    check("occasions never decrease from snapshot to cutoff", (occ_now >= b["occasions"]).all())
    check("backtest segment counts add up", int(bt.drop(index="ALL")["customers"].sum()) == len(b))

    # ---------- 11. validation ----------
    say("\n== 11. Validation: missing values, duplicates, score ranges ==")
    req = ["orders", "occasions", "first_purchase", "last_purchase", "recency", "tenure", "monetary",
           "r_score", "f_score", "m_score", "segment", "state", "last_order_id", "last_order_status"]
    opt = ["last_order_late", "last_order_review_score"]
    na = t[req + opt].isna().sum()
    show(pd.DataFrame({"missing": na, "allowed": [c in opt for c in na.index]}))
    say("(last_order_late is blank when the last order was not delivered with dates; review blank when none.)")
    say("-- R score ranges (main scope)")
    show(ranges(t, "r_score", "recency"))
    say("-- M score ranges (main scope)")
    show(ranges(t, "m_score", "monetary"))
    say("-- F score counts")
    show(t["f_score"].value_counts().sort_index().to_frame("customers"))
    check("no missing values in required customer columns", int(na[req].sum()) == 0)
    check("no duplicate customers", t.index.is_unique and t.index.notna().all())
    for c in ("r_score", "f_score", "m_score"):
        check(f"{c} within 1-5", t[c].between(1, 5).all())
    check("all five R and M scores used", set(t["r_score"]) == set(range(1, 6)) == set(t["m_score"]))
    check("f_score = min(occasions, 5)", (t["f_score"] == t["occasions"].clip(upper=5)).all())
    check("1 <= occasions <= orders", ((t["occasions"] >= 1) & (t["occasions"] <= t["orders"])).all())
    check("recency >= 0 and tenure >= recency", ((t["recency"] >= 0) & (t["tenure"] >= t["recency"])).all())
    check("monetary > 0", (t["monetary"] > 0).all())
    check("R score never decreases as recency shortens", t.groupby("r_score")["recency"].max().is_monotonic_decreasing)
    check("M score never decreases as spend rises", t.groupby("m_score")["monetary"].min().is_monotonic_increasing)
    check("orders: customer total = in-scope orders", int(t["orders"].sum()) == len(scope))

    # ---------- 12. customer CSV ----------
    say("\n== 12. Customer-level output ==")
    rel = CSV.relative_to(ROOT).as_posix()
    ignored = git_rc("check-ignore", "-q", rel) == 0
    tracked = git_rc("ls-files", "--error-unmatch", rel) == 0
    check(f"{rel} is ignored by Git and not tracked", ignored and not tracked)
    if ignored and not tracked:
        out = t.reset_index().rename(columns={"cust": "customer_unique_id", "recency": "recency_days",
                                              "tenure": "tenure_days"})
        out["avg_order_value"] = (out["monetary"] / out["orders"]).round(2)
        out["monetary"] = out["monetary"].round(2)
        out["rfm_code"] = out["r_score"].astype(str) + out["f_score"].astype(str) + out["m_score"].astype(str)
        out["last_order_late"] = out["last_order_late"].astype("Int64")
        out["last_order_review_score"] = out["last_order_review_score"].astype("Int64")
        cols_out = ["customer_unique_id", "first_purchase", "last_purchase", "recency_days", "tenure_days", "orders",
                    "occasions", "monetary", "avg_order_value", "r_score", "f_score", "m_score", "rfm_code",
                    "segment", "state", "last_order_id", "last_order_status", "last_order_late",
                    "last_order_review_score"]
        out = out[cols_out]
        CSV.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(CSV, index=False, encoding="utf-8", date_format="%Y-%m-%d %H:%M:%S")
        back = pd.read_csv(CSV)
        say(f"Written: {rel} ({len(back):,} rows, {len(back.columns)} columns)")
        must = [c for c in cols_out if c not in ("last_order_late", "last_order_review_score")]
        check("CSV rows = customers", len(back) == len(t))
        check("CSV: no duplicate customers", back["customer_unique_id"].is_unique)
        check("CSV: no missing values in required columns", int(back[must].isna().sum().sum()) == 0)
        check("CSV: monetary sum = in-scope item revenue", close(back["monetary"].sum(), total, 0.5))
        check("CSV: segment counts match", back["segment"].value_counts().sort_index().equals(counts.sort_index()))
        check("CSV: scores within 1-5", all(back[c].between(1, 5).all() for c in ("r_score", "f_score", "m_score")))
    else:
        say(f"NOT written: {rel} is not Git-ignored (or is tracked). Needs a .gitignore rule first.")

    # ---------- summary ----------
    say("\n== KEY RESULTS ==")
    for k in key:
        say("  " + k)
    check("module8_rfm_profile.txt unchanged at end of run", sha(PROFILE_TXT) == before)
    say("\n== CHECKS ==")
    for label, ok in checks:
        say(f"  {'PASS' if ok else 'FAIL'}  {label}")
    failed = sum(not ok for _, ok in checks)
    say(f"\n{len(checks) - failed} of {len(checks)} checks passed.")
    say("OVERALL: ALL CHECKS PASSED" if failed == 0 else f"OVERALL: {failed} CHECK(S) FAILED")
    return failed


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()
    failed = 1
    try:
        failed = main(args.overwrite)
    except Stop as e:
        say(f"STOPPED: {e}")
    except Exception:
        say("ERROR:\n" + traceback.format_exc())
    finally:
        if WRITE_REPORT:
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"\nSaved: {OUT}")
        else:
            print("\nReport not written.")
    sys.exit(1 if failed else 0)