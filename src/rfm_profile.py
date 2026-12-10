"""Module 8.0: RFM profile (read-only).

Checks the scope and the inputs for RFM segmentation before scoring is finalised.

Approved methodology
  customer   = customer_unique_id
  scope      = revenue orders (is_revenue_order) purchased on or before the cutoff,
               excluding revenue orders with no order_items (items_total NULL)
  cutoff     = 2018-08-21 23:59:59 (same as Module 5, src/retention_final.py)
  recency    = DATE(cutoff) - DATE(last purchase) in days (0 = bought on the cutoff day)
  frequency  = purchase occasions anchored at 24 hours: an occasion starts with an order;
               orders less than 24 h after that start belong to it; the next order 24 h or
               more after the start opens a new occasion (extends Module 5 "1day" rule)
  monetary   = SUM(items_total) = item price only, no freight, all in-scope orders
  scores     = R and M: quintiles of the percentile rank, ties share a score (5 = best);
               F: min(occasions, 5)
  segments   = PROVISIONAL here, used only for the delivered-only sensitivity check

Runs SELECT queries only and writes nothing to the database. Saves its output to
reports/results/module8_rfm_profile.txt.

Run from the project root:
    venv\\Scripts\\python.exe src\\rfm_profile.py
"""
from __future__ import annotations

import math
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

OUT = Path(__file__).resolve().parents[1] / "reports" / "results" / "module8_rfm_profile.txt"
CUTOFF = pd.Timestamp("2018-08-21 23:59:59")
ANCHOR = pd.Timedelta(hours=24)

# Figures validated in earlier modules and in the Module 8 read-only investigation
M4_ORDERS, M4_CUSTOMERS, M4_ITEMS = 98207, 94990, 13494400.74
M5_AFTER_ORDERS = 684                                  # Module 5 check
INV_AFTER_ITEMS, INV_KEPT_CUSTOMERS = 76294.69, 94333  # Module 8 investigation
M5_R1 = {"original": 2888, "1day": 2040, "consec1day": 2038}
M6_NO_ITEM_ORDERS = 8
M7_DELIVERED_ORDERS, M7_DELIVERED_CUSTOMERS, M7_DELIVERED_ITEMS = 96478, 93358, 13221498.11
PRE2017_ORDERS, PRE2017_CUSTOMERS = 296, 293

SEG_ORDER = ["Champions", "Loyal Customers", "At Risk", "New Customers", "Promising",
             "About to Sleep", "Lapsed High-Value", "Hibernating"]

SQL_ORDERS = """
SELECT o.order_id, c.customer_unique_id AS cust, o.order_purchase_timestamp AS ts,
       o.order_status AS status, o.items_total
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
WHERE o.is_revenue_order
"""
SQL_ITEMS = "SELECT order_id, SUM(price) AS item_price FROM order_items GROUP BY order_id"
SQL_INDEP = """
SELECT COUNT(*) AS orders, COUNT(DISTINCT customer_unique_id) AS customers, SUM(ip) AS items
FROM (
  SELECT o.order_id, c.customer_unique_id,
         (SELECT SUM(i.price) FROM order_items i WHERE i.order_id = o.order_id) AS ip
  FROM orders o
  JOIN customers c ON c.customer_id = o.customer_id
  WHERE o.is_revenue_order AND o.order_purchase_timestamp <= :cutoff {extra}
) t
WHERE ip IS NOT NULL
"""

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)

lines: list[str] = []
checks: list[tuple[str, bool]] = []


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


def close(a: float, b: float) -> bool:
    return abs(float(a) - float(b)) < 0.005


def occasions(df: pd.DataFrame) -> pd.Series:
    """Purchase occasions per customer, anchored at 24 hours from each occasion's first order."""
    df = df.sort_values(["cust", "ts", "order_id"])
    out = dict.fromkeys(df["cust"].unique(), 1)
    sizes = df.groupby("cust").size()
    multi = df[df["cust"].isin(sizes.index[sizes > 1])]
    for cust, ts in multi.groupby("cust", sort=False)["ts"]:
        k, anchor = 0, None
        for x in ts:
            if anchor is None or x - anchor >= ANCHOR:
                k += 1
                anchor = x
        out[cust] = k
    return pd.Series(out, name="occasions").sort_index()


def consecutive(df: pd.DataFrame) -> pd.Series:
    """Sensitivity: a new occasion whenever the gap to the previous order is 24 h or more."""
    df = df.sort_values(["cust", "ts", "order_id"])
    gap = df.groupby("cust")["ts"].diff()
    return (1 + (gap >= ANCHOR).groupby(df["cust"]).sum()).sort_index()


def score(s: pd.Series) -> pd.Series:
    """1-5 quintile score from the percentile rank; tied values share a score."""
    pct = s.rank(method="average", pct=True)
    return np.ceil(pct * 5 - 1e-9).clip(1, 5).astype(int)


def provisional_segment(t: pd.DataFrame) -> np.ndarray:
    rep, r, m = t["f_score"] >= 2, t["r_score"], t["m_score"]
    conds = [rep & (r >= 4), rep & (r == 3), rep & (r <= 2),
             ~rep & (r == 5), ~rep & (r == 4), ~rep & (r == 3), ~rep & (r <= 2) & (m >= 4)]
    return np.select(conds, SEG_ORDER[:7], default="Hibernating")


def build(scope: pd.DataFrame) -> pd.DataFrame:
    g = scope.groupby("cust")
    t = pd.DataFrame({
        "orders": g["order_id"].nunique(),
        "first_purchase": g["ts"].min(),
        "last_purchase": g["ts"].max(),
        "monetary": g["items_total"].sum(),
    }).sort_index()
    t["occasions"] = occasions(scope).reindex(t.index)
    t["recency"] = (CUTOFF.normalize() - t["last_purchase"].dt.normalize()).dt.days
    t["r_score"] = score(-t["recency"])
    t["f_score"] = t["occasions"].clip(upper=5).astype(int)
    t["m_score"] = score(t["monetary"].round(2))
    t["segment"] = provisional_segment(t)
    return t


def score_table(t: pd.DataFrame, score_col: str, value_col: str) -> pd.DataFrame:
    g = t.groupby(score_col)[value_col]
    out = pd.DataFrame({"customers": g.size(), "min": g.min(), "median": g.median(), "max": g.max()})
    out["pct_customers"] = 100 * out["customers"] / len(t)
    return out


def main() -> int:
    with get_engine().connect() as conn:
        o = pd.read_sql(text(SQL_ORDERS), conn)
        items = pd.read_sql(text(SQL_ITEMS), conn)
        cut = {"cutoff": CUTOFF.to_pydatetime()}
        ind = conn.execute(text(SQL_INDEP.format(extra="")), cut).one()
        ind_d = conn.execute(text(SQL_INDEP.format(extra="AND o.order_status = 'delivered'")), cut).one()

    o["ts"] = pd.to_datetime(o["ts"])
    o["items_total"] = pd.to_numeric(o["items_total"], errors="coerce").astype(float)
    items["item_price"] = pd.to_numeric(items["item_price"], errors="coerce").astype(float)

    say(f"MODULE 8.0 - RFM PROFILE  ({datetime.now():%Y-%m-%d %H:%M:%S})")
    say(f"Observation cutoff (same as Module 5): {CUTOFF} | occasion anchor: 24 hours")

    # ---------- P0 ----------
    say("\n== P0. Base: all revenue orders (Module 4 / Module 5 scope) ==")
    say(f"Revenue orders {len(o):,} | customers {o['cust'].nunique():,} | items_total {o['items_total'].sum():,.2f}")
    say(f"First purchase {o['ts'].min()} | last purchase {o['ts'].max()}")
    check(f"revenue orders = {M4_ORDERS:,} (Module 4/5)", len(o) == M4_ORDERS)
    check(f"customers = {M4_CUSTOMERS:,} (Module 5)", o["cust"].nunique() == M4_CUSTOMERS)
    check(f"items_total = {M4_ITEMS:,.2f} (Module 4/5)", close(o["items_total"].sum(), M4_ITEMS))
    check("one row per order_id", o["order_id"].is_unique)
    mi = o.merge(items, on="order_id", how="left")
    has = mi["item_price"].notna()
    check("items_total = SUM(order_items.price) for every order with items",
          (mi.loc[has, "items_total"] - mi.loc[has, "item_price"]).abs().max() < 0.005)
    check("items_total is NULL exactly when an order has no order_items", (has == mi["items_total"].notna()).all())

    # ---------- P1 ----------
    say("\n== P1. Data tail: revenue orders per purchase date (last 21 dates) ==")
    d = o.groupby(o["ts"].dt.normalize()).size().tail(21)
    show(pd.DataFrame({"revenue_orders": d.values,
                       "in_scope": np.where(d.index <= CUTOFF, "yes", "no (after cutoff)")},
                      index=d.index.date))

    # ---------- P2 ----------
    after = o["ts"] > CUTOFF
    noitem = o["items_total"].isna()
    inscope = ~after & ~noitem
    scope = o[inscope].copy()

    def part(label: str, mask: pd.Series) -> dict:
        sub = o[mask]
        return {"step": label, "orders": int(mask.sum()), "items_total": float(sub["items_total"].sum()),
                "customers_in_subset": sub["cust"].nunique()}

    say("\n== P2. Scope bridge (Module 4/5 revenue orders -> RFM scope) ==")
    br = pd.DataFrame([
        part("all revenue orders", pd.Series(True, index=o.index)),
        part("minus: purchased after cutoff", after),
        part("minus: no items, on/before cutoff", noitem & ~after),
        part("(info) no items, after cutoff", noitem & after),
        part("= IN SCOPE", inscope),
    ]).set_index("step")
    show(br)
    all_c, kept_c, scope_c = set(o["cust"]), set(o.loc[~after, "cust"]), set(scope["cust"])
    say(f"Customers: all {len(all_c):,} | with an order on/before cutoff {len(kept_c):,} "
        f"| dropped (orders only after cutoff) {len(all_c - kept_c):,} "
        f"| dropped (only remaining order has no items) {len(kept_c - scope_c):,} | in scope {len(scope_c):,}")
    say(f"Independent SQL (orders with order_items, on/before cutoff): orders {int(ind[0]):,} "
        f"| customers {int(ind[1]):,} | SUM(price) {float(ind[2]):,.2f}")
    check(f"orders after cutoff = {M5_AFTER_ORDERS} (Module 5)", int(after.sum()) == M5_AFTER_ORDERS)
    check(f"items after cutoff = {INV_AFTER_ITEMS:,.2f} (investigation)", close(o.loc[after, "items_total"].sum(), INV_AFTER_ITEMS))
    check(f"customers with an order on/before cutoff = {INV_KEPT_CUSTOMERS:,} (investigation)", len(kept_c) == INV_KEPT_CUSTOMERS)
    check(f"revenue orders without items = {M6_NO_ITEM_ORDERS} (Module 6 M1)", int(noitem.sum()) == M6_NO_ITEM_ORDERS)
    check("bridge: all - after cutoff - no-item (on/before) = in scope",
          len(o) - int(after.sum()) - int((noitem & ~after).sum()) == int(inscope.sum()))
    check("bridge: items_total all - after cutoff = in scope",
          close(o["items_total"].sum() - o.loc[after, "items_total"].sum(), scope["items_total"].sum()))
    check("in-scope orders = independent SQL", int(inscope.sum()) == int(ind[0]))
    check("in-scope customers = independent SQL", len(scope_c) == int(ind[1]))
    check("in-scope item revenue = independent SQL SUM(order_items.price)", close(scope["items_total"].sum(), float(ind[2])))

    # ---------- P3 ----------
    say("\n== P3. Frequency definitions on ALL revenue orders (reproduces Module 5 R1) ==")
    ord_all = o.groupby("cust")["order_id"].nunique().sort_index()
    con_all = consecutive(o).reindex(ord_all.index)
    occ_all = occasions(o).reindex(ord_all.index)
    fd = pd.DataFrame({"distinct_orders": ord_all.clip(upper=5).value_counts(),
                       "consecutive_24h": con_all.clip(upper=5).value_counts(),
                       "anchored_24h": occ_all.clip(upper=5).value_counts()}).fillna(0).astype(int).sort_index()
    fd.index = [str(i) if i < 5 else "5+" for i in fd.index]
    fd.index.name = "purchases"
    show(fd)
    n2 = {"original": int((ord_all >= 2).sum()), "consec1day": int((con_all >= 2).sum()), "1day": int((occ_all >= 2).sum())}
    say(f"Customers with 2+: distinct orders {n2['original']:,} | consecutive 24h {n2['consec1day']:,} | anchored 24h {n2['1day']:,}")
    check(f"distinct orders 2+ = {M5_R1['original']:,} (Module 5 R1 original)", n2["original"] == M5_R1["original"])
    check(f"consecutive 24h 2+ = {M5_R1['consec1day']:,} (Module 5 R1 consec1day)", n2["consec1day"] == M5_R1["consec1day"])
    check(f"anchored 24h 2+ = {M5_R1['1day']:,} (Module 5 R1 1day)", n2["1day"] == M5_R1["1day"])
    check("anchored occasions >= consecutive occasions for every customer", (occ_all >= con_all).all())
    check("anchored occasions <= distinct orders for every customer", (occ_all <= ord_all).all())

    # ---------- P4 ----------
    t = build(scope)
    total = t["monetary"].sum()
    say("\n== P4. In-scope customer measures ==")
    say(f"Customers {len(t):,} | orders {int(t['orders'].sum()):,} | occasions {int(t['occasions'].sum()):,} "
        f"| orders merged into an earlier occasion {int(t['orders'].sum() - t['occasions'].sum()):,} | item revenue {total:,.2f}")

    say("-- P4a. Frequency (anchored occasions) and F score")
    ff = pd.DataFrame({"customers": t["f_score"].value_counts().sort_index()})
    ff["pct_customers"] = 100 * ff["customers"] / len(t)
    ff["revenue_pct"] = 100 * t.groupby("f_score")["monetary"].sum() / total
    ff.index = [f"F{i} ({i}{'+' if i == 5 else ''} occasion{'s' if i > 1 else ''})" for i in ff.index]
    show(ff)
    say(f"Repeat customers (F>=2): {int((t['f_score'] >= 2).sum()):,} | by distinct orders: {int((t['orders'] >= 2).sum()):,}")

    say("-- P4b. Recency (days from last purchase to cutoff)")
    show(t["recency"].quantile([0, .1, .25, .5, .75, .9, 1]).to_frame("days").rename_axis("quantile"))
    say("R score ranges (R5 = most recent):")
    show(score_table(t, "r_score", "recency"))

    say("-- P4c. Monetary (item price, no freight)")
    show(t["monetary"].quantile([0, .1, .25, .5, .75, .9, .99, 1]).to_frame("monetary").rename_axis("quantile"))
    say("M score ranges (M5 = highest spend):")
    show(score_table(t, "m_score", "monetary"))
    top = t["monetary"].sort_values(ascending=False).head(math.ceil(0.2 * len(t))).sum()
    say(f"Top 20% of customers by spend: {100 * top / total:.1f}% of revenue "
        f"| repeat customers (F>=2): {100 * t.loc[t['f_score'] >= 2, 'monetary'].sum() / total:.1f}% of revenue "
        f"| mean spend {t['monetary'].mean():.2f} | mean order value {total / t['orders'].sum():.2f}")

    check("one row per customer", t.index.is_unique)
    check("orders summed over customers = in-scope orders", int(t["orders"].sum()) == len(scope))
    check("monetary summed over customers = in-scope item revenue", close(total, scope["items_total"].sum()))
    check("no missing recency, frequency or monetary", t[["recency", "occasions", "monetary"]].notna().all().all())
    check("recency >= 0 and last purchase <= cutoff", (t["recency"] >= 0).all() and (t["last_purchase"] <= CUTOFF).all())
    check("monetary > 0 for every customer", (t["monetary"] > 0).all())
    check("all R, F, M scores between 1 and 5", t[["r_score", "f_score", "m_score"]].isin(range(1, 6)).all().all())
    check("tied recency values share one R score", t.groupby("recency")["r_score"].nunique().max() == 1)
    check("tied monetary values share one M score", t.groupby(t["monetary"].round(2))["m_score"].nunique().max() == 1)
    check("R score never falls as recency improves", (t.groupby("recency")["r_score"].first().diff().dropna() <= 0).all())
    check("rebuilding the customer table gives identical results", build(scope).equals(t))

    # ---------- P5 ----------
    say("\n== P5. Purchases before January 2017 ==")
    pre_all = o[o["ts"] < "2017-01-01"]
    only_pre = t["last_purchase"] < "2017-01-01"
    say(f"All revenue orders: {len(pre_all):,} orders | {pre_all['cust'].nunique():,} customers | {pre_all['items_total'].sum():,.2f}")
    say(f"In scope: customers whose purchases are all before 2017: {int(only_pre.sum()):,} "
        f"| their R scores: {sorted(t.loc[only_pre, 'r_score'].unique().tolist())}")
    check(f"pre-2017 revenue orders = {PRE2017_ORDERS} (investigation)", len(pre_all) == PRE2017_ORDERS)
    check(f"pre-2017 customers = {PRE2017_CUSTOMERS} (investigation)", pre_all["cust"].nunique() == PRE2017_CUSTOMERS)
    check("customers with only pre-2017 purchases all have R = 1", (t.loc[only_pre, "r_score"] == 1).all())

    # ---------- P6 ----------
    say("\n== P6. PROVISIONAL segment sizes (rules from the approved plan; final in Module 8.1) ==")
    seg = t.groupby("segment").agg(customers=("monetary", "size"), revenue=("monetary", "sum"),
                                   median_recency=("recency", "median"), avg_monetary=("monetary", "mean"))
    seg["pct_customers"] = 100 * seg["customers"] / len(t)
    seg["pct_revenue"] = 100 * seg["revenue"] / total
    seg = seg.reindex([s for s in SEG_ORDER if s in seg.index])
    show(seg)
    check("segment counts add up to customers", int(seg["customers"].sum()) == len(t))

    # ---------- P7 ----------
    say("\n== P7. Sensitivity: delivered orders only ==")
    dl_all = o[o["status"] == "delivered"]
    say(f"All delivered orders (Module 7 scope): {len(dl_all):,} orders | {dl_all['cust'].nunique():,} customers "
        f"| {dl_all['items_total'].sum():,.2f}")
    check(f"delivered orders = {M7_DELIVERED_ORDERS:,} (Module 7)", len(dl_all) == M7_DELIVERED_ORDERS)
    check(f"delivered customers = {M7_DELIVERED_CUSTOMERS:,} (Module 7)", dl_all["cust"].nunique() == M7_DELIVERED_CUSTOMERS)
    check(f"delivered item revenue = {M7_DELIVERED_ITEMS:,.2f} (Module 7)", close(dl_all["items_total"].sum(), M7_DELIVERED_ITEMS))

    dscope = scope[scope["status"] == "delivered"]
    td = build(dscope)
    comp = pd.DataFrame([
        {"scope": "revenue orders (main)", "customers": len(t), "orders": int(t["orders"].sum()),
         "item_revenue": float(total), "repeat_F2plus": int((t["f_score"] >= 2).sum())},
        {"scope": "delivered only", "customers": len(td), "orders": int(td["orders"].sum()),
         "item_revenue": float(td["monetary"].sum()), "repeat_F2plus": int((td["f_score"] >= 2).sum())},
    ]).set_index("scope")
    show(comp)
    common = t.index.intersection(td.index)
    say(f"Customers only in the main scope (no delivered order on/before cutoff): {len(t.index.difference(td.index)):,}")
    say(f"Customers in both scopes: {len(common):,}. Share with the same score / segment:")
    same = pd.DataFrame({"same_pct": {k: 100 * (t.loc[common, k] == td.loc[common, k]).mean()
                                      for k in ["r_score", "f_score", "m_score", "segment"]}})
    show(same)
    moved = pd.crosstab(t.loc[common, "segment"], td.loc[common, "segment"]).reindex(
        index=[s for s in SEG_ORDER if s in set(t.loc[common, "segment"])],
        columns=[s for s in SEG_ORDER if s in set(td.loc[common, "segment"])], fill_value=0)
    say("Segment (rows = main scope) vs segment (columns = delivered only):")
    show(moved)
    check("delivered-only customers are a subset of the main scope", td.index.isin(t.index).all())
    check("delivered-only orders = independent SQL", int(td["orders"].sum()) == int(ind_d[0]))
    check("delivered-only customers = independent SQL", len(td) == int(ind_d[1]))
    check("delivered-only item revenue = independent SQL", close(td["monetary"].sum(), float(ind_d[2])))

    # ---------- checks ----------
    say("\n== CHECKS ==")
    for label, ok in checks:
        say(f"  {'PASS' if ok else 'FAIL'}  {label}")
    failed = sum(not ok for _, ok in checks)
    say(f"\n{len(checks) - failed} of {len(checks)} checks passed.")
    say("OVERALL: ALL CHECKS PASSED" if failed == 0 else f"OVERALL: {failed} CHECK(S) FAILED")
    return failed


if __name__ == "__main__":
    failed = 1
    try:
        failed = main()
    finally:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nSaved: {OUT}")
    sys.exit(1 if failed else 0)
