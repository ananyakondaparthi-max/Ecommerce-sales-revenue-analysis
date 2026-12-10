"""Module 7: geography analysis (read-only).

Six questions about location, using delivered orders only:
  1. Where does revenue come from (by customer state)?
  2. How do order value and freight differ by state?
  3. How do delivery time and late deliveries differ by state?
  4. How do review scores differ by state, and does late delivery explain it?
  5. Does shipping to another state, or further away, cost more and take longer?
  6. Which cities matter most?

Definitions
  revenue        = sum of item price (freight reported separately)
  delivery days  = delivered-to-customer minus purchase timestamp
  late           = delivered DATE after estimated delivery DATE (date-level,
                   because the estimate is stored at midnight)
  review score   = latest review per order
  rankings       = states/cities with at least MIN_ORDERS delivered orders
  distance       = straight-line km, customer to seller (farthest seller if several)

Runs SELECT queries only; changes nothing in the database. Saves a copy of
the output to reports/results/module7_geography_analysis.txt.

Run from the project root:
    venv\\Scripts\\python.exe src\\geography_analysis.py
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

OUT = Path(__file__).resolve().parents[1] / "reports" / "results" / "module7_geography_analysis.txt"
MIN_ORDERS = 100
LAT_MIN, LAT_MAX, LNG_MIN, LNG_MAX = -34.0, 5.5, -74.0, -34.0  # rough box around Brazil
DIST_BANDS = [0, 100, 500, 1000, 2000, np.inf]
DIST_LABELS = ["0-100 km", "100-500 km", "500-1000 km", "1000-2000 km", "2000+ km"]
ROUND = {"revenue": 0, "orders": 0, "customers": 0, "aov": 2, "items_per_order": 2,
         "avg_score": 2, "score_on_time": 2, "score_late": 2, "freight_per_item": 2}

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)

lines: list[str] = []


def say(s: object = "") -> None:
    print(s)
    lines.append(str(s))


def show(df: pd.DataFrame) -> None:
    df = df.reset_index()
    for c in df.columns:
        if pd.api.types.is_float_dtype(df[c]):
            d = ROUND.get(c, 1)
            df[c] = df[c].round().astype("Int64") if d == 0 else df[c].round(d)
    say(df.to_string(index=False))


def in_brazil(lat: pd.Series, lng: pd.Series) -> pd.Series:
    return lat.between(LAT_MIN, LAT_MAX) & lng.between(LNG_MIN, LNG_MAX)


def haversine_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = (np.radians(x.astype(float)) for x in (lat1, lng1, lat2, lng2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371.0 * np.arcsin(np.sqrt(a))


def spearman(a: pd.Series, b: pd.Series) -> float:
    m = a.notna() & b.notna()
    return a[m].rank().corr(b[m].rank())


def summarise(df: pd.DataFrame, by) -> pd.DataFrame:
    g = df.groupby(by, observed=True)
    return pd.DataFrame({
        "orders": g.size(),
        "revenue": g["revenue"].sum(),
        "aov": g["revenue"].mean(),
        "items_per_order": g["n_items"].mean(),
        "freight_pct": 100 * g["freight"].sum() / g["revenue"].sum(),
        "median_days": g["delivery_days"].median(),
        "late_pct": 100 * g["late"].mean(),
        "avg_score": g["review_score"].mean(),
        "low_score_pct": 100 * g["low_score"].mean(),
    })


def main() -> None:
    engine = get_engine()
    with engine.connect() as conn:

        def q(sql: str) -> pd.DataFrame:
            return pd.read_sql(text(sql), conn)

        say(f"MODULE 7 - GEOGRAPHY ANALYSIS  ({datetime.now():%Y-%m-%d %H:%M:%S})")
        say(f"Database: {q('SELECT DATABASE() AS db').iloc[0, 0]}")

        cols = q("""
            SELECT c.table_name AS t, c.column_name AS col
            FROM information_schema.columns c
            JOIN information_schema.tables b
              ON b.table_schema = c.table_schema AND b.table_name = c.table_name
            WHERE c.table_schema = DATABASE() AND b.table_type = 'BASE TABLE'
        """)
        tables = cols.groupby("t")["col"].apply(set).to_dict()

        need = {
            "customers": ("customer_id", "customer_unique_id", "customer_state", "customer_city",
                          "customer_lat", "customer_lng"),
            "sellers": ("seller_id", "seller_state", "seller_lat", "seller_lng"),
            "orders": ("order_id", "customer_id", "order_status", "order_purchase_timestamp",
                       "order_delivered_customer_date", "order_estimated_delivery_date"),
            "order_items": ("order_id", "seller_id", "price", "freight_value"),
            "reviews": ("order_id", "review_score"),
        }
        found = {}
        for role, c in need.items():
            hits = sorted(t for t, cs in tables.items() if set(c) <= cs)
            found[role] = hits[0] if hits else None
        if not all(found.values()):
            for role, t in found.items():
                if not t:
                    say(f"STOPPED: no table has all of {need[role]} (needed for {role}).")
            say("Tables and columns:")
            for t, cs in sorted(tables.items()):
                say(f"   {t}: {', '.join(sorted(cs))}")
            return
        C, S, O, I, R = (found[k] for k in need)
        say("Tables: " + ", ".join(f"{k}={v}" for k, v in found.items()))

        items = q(f"""
            SELECT i.order_id, i.price, i.freight_value,
                   o.order_purchase_timestamp AS purchased,
                   o.order_delivered_customer_date AS delivered,
                   o.order_estimated_delivery_date AS estimated,
                   c.customer_unique_id, c.customer_state, c.customer_city,
                   c.customer_lat, c.customer_lng,
                   s.seller_state, s.seller_lat, s.seller_lng
            FROM `{I}` i
            JOIN `{O}` o ON o.order_id = i.order_id
            JOIN `{C}` c ON c.customer_id = o.customer_id
            JOIN `{S}` s ON s.seller_id = i.seller_id
            WHERE o.order_status = 'delivered'
        """)
        rcols = "order_id, review_score" + (", is_latest_review" if "is_latest_review" in tables[R] else "")
        reviews = q(f"SELECT {rcols} FROM `{R}`")

    # ---------- prepare item and order level data ----------
    for c in ("purchased", "delivered", "estimated"):
        items[c] = pd.to_datetime(items[c], errors="coerce")
    for c in ("price", "freight_value", "customer_lat", "customer_lng", "seller_lat", "seller_lng"):
        items[c] = pd.to_numeric(items[c], errors="coerce")

    coords_ok = in_brazil(items["customer_lat"], items["customer_lng"]) & in_brazil(items["seller_lat"], items["seller_lng"])
    dist = haversine_km(items["customer_lat"], items["customer_lng"], items["seller_lat"], items["seller_lng"])
    items["distance_km"] = dist.where(coords_ok)
    items["same_state"] = items["customer_state"] == items["seller_state"]

    if "is_latest_review" in reviews.columns:
        keep = reviews["is_latest_review"].astype(str).str.strip().str.lower().isin(["1", "1.0", "true"])
        reviews = reviews[keep].copy()
    reviews["review_score"] = pd.to_numeric(reviews["review_score"], errors="coerce")
    rev = reviews.groupby("order_id", as_index=False)["review_score"].mean()

    orders = items.groupby("order_id").agg(
        customer=("customer_unique_id", "first"),
        state=("customer_state", "first"),
        city=("customer_city", "first"),
        purchased=("purchased", "first"),
        delivered=("delivered", "first"),
        estimated=("estimated", "first"),
        revenue=("price", "sum"),
        freight=("freight_value", "sum"),
        n_items=("price", "size"),
        same_all=("same_state", "all"),
        same_any=("same_state", "any"),
        distance_km=("distance_km", "max"),
    ).reset_index()
    orders["route"] = np.select([orders["same_all"], ~orders["same_any"]],
                                ["same state", "different state"], default="mixed")
    days = (orders["delivered"] - orders["purchased"]).dt.total_seconds() / 86400
    timed = days.notna() & (days >= 0) & orders["estimated"].notna()
    n_timed = int(timed.sum())
    orders["delivery_days"] = days.where(timed)
    late = orders["delivered"].dt.normalize() > orders["estimated"].dt.normalize()
    orders["late"] = late.astype(float).where(timed)
    orders = orders.merge(rev, on="order_id", how="left")
    orders["low_score"] = (orders["review_score"] <= 2).astype(float).where(orders["review_score"].notna())

    total_rev = orders["revenue"].sum()
    nat = summarise(orders.assign(scope="ALL"), "scope").iloc[0]

    # ---------- 0. base ----------
    say("\n== 0. Base (delivered orders) ==")
    say(f"Orders: {len(orders):,} | item lines: {len(items):,} | unique customers: {orders['customer'].nunique():,}")
    say(f"Revenue (item price): {total_rev:,.2f} | freight: {orders['freight'].sum():,.2f}")
    say(f"With valid delivery timing: {n_timed:,} | with a review: {int(orders['review_score'].notna().sum()):,} "
        f"| with a distance: {int(orders['distance_km'].notna().sum()):,}")
    say("Scope: delivered orders only (needed for delivery time, late % and reviews). Module 4 revenue uses is_revenue_order, which also counts shipped/invoiced/processing orders, so it is about 2% higher.")
    say(f"National: AOV {nat['aov']:.2f} | freight {nat['freight_pct']:.1f}% of price | median {nat['median_days']:.1f} days "
        f"| late {nat['late_pct']:.1f}% | avg score {nat['avg_score']:.2f} | 1-2 stars {nat['low_score_pct']:.1f}%")

    # ---------- 1. concentration ----------
    say("\n== 1. Revenue by customer state ==")
    st = summarise(orders, "state")
    st["customers"] = orders.groupby("state")["customer"].nunique()
    st = st.sort_values("revenue", ascending=False)
    st["order_share_pct"] = 100 * st["orders"] / len(orders)
    st["rev_share_pct"] = 100 * st["revenue"] / total_rev
    st["cum_rev_pct"] = st["rev_share_pct"].cumsum()
    show(st[["orders", "customers", "revenue", "order_share_pct", "rev_share_pct", "cum_rev_pct"]])
    n80 = int((st["cum_rev_pct"] < 80).sum()) + 1
    say(f"Top 3 states: {st['rev_share_pct'].head(3).sum():.1f}% of revenue | {n80} states reach 80%")
    if "SP" in st.index:
        say(f"SP: {st.loc['SP', 'rev_share_pct']:.1f}% of revenue vs {st.loc['SP', 'order_share_pct']:.1f}% of orders")
    say(f"(Customers summed over states = {int(st['customers'].sum()):,}; the gap to the unique total is customers in 2+ states.)")

    ranked = st[st["orders"] >= MIN_ORDERS]
    small = sorted(st.index[st["orders"] < MIN_ORDERS])
    say(f"Not ranked in sections 2-5 (fewer than {MIN_ORDERS} orders): {', '.join(small) or 'none'}")

    # ---------- 2. value ----------
    say("\n== 2. Order value and freight by state (ranked states, highest AOV first) ==")
    show(ranked[["orders", "aov", "items_per_order", "freight_pct"]].sort_values("aov", ascending=False))
    say(f"Rank correlation, AOV vs freight %: {spearman(ranked['aov'], ranked['freight_pct']):.2f}")

    # ---------- 3. delivery ----------
    say("\n== 3. Delivery by state (ranked states, most late first) ==")
    show(ranked[["orders", "median_days", "late_pct"]].sort_values("late_pct", ascending=False))
    say(f"Median days range: {ranked['median_days'].min():.1f} to {ranked['median_days'].max():.1f} "
        f"| late % range: {ranked['late_pct'].min():.1f} to {ranked['late_pct'].max():.1f}")

    # ---------- 4. satisfaction ----------
    say("\n== 4. Review scores by state (ranked states, lowest score first) ==")
    sat = ranked[["orders", "avg_score", "low_score_pct", "late_pct"]].copy()
    sat["score_on_time"] = orders[orders["late"] == 0].groupby("state")["review_score"].mean()
    sat["score_late"] = orders[orders["late"] == 1].groupby("state")["review_score"].mean()
    show(sat.sort_values("avg_score"))
    on_time = orders.loc[orders["late"] == 0, "review_score"].mean()
    was_late = orders.loc[orders["late"] == 1, "review_score"].mean()
    say(f"National avg score: on time {on_time:.2f} vs late {was_late:.2f}")
    say(f"Rank correlation across states: late % vs avg score {spearman(sat['late_pct'], sat['avg_score']):.2f} "
        f"| median days vs avg score {spearman(ranked['median_days'], ranked['avg_score']):.2f}")
    say(f"Score spread across states: all orders {sat['avg_score'].max() - sat['avg_score'].min():.2f} "
        f"vs on-time orders only {sat['score_on_time'].max() - sat['score_on_time'].min():.2f} "
        f"(the share of the gap that disappears among on-time orders is roughly what late delivery explains)")

    # ---------- 5. routes and distance ----------
    say("\n== 5a. Same-state vs different-state orders ==")
    rt = summarise(orders, "route")
    rt["share_pct"] = 100 * rt["orders"] / len(orders)
    rt["median_km"] = orders.groupby("route")["distance_km"].median()
    show(rt[["orders", "share_pct", "median_km", "aov", "freight_pct", "median_days", "late_pct", "avg_score"]])

    say("\n== 5b. By distance to seller (orders with valid coordinates) ==")
    od = orders[orders["distance_km"].notna()].copy()
    od["band"] = pd.cut(od["distance_km"], DIST_BANDS, labels=DIST_LABELS, right=False)
    db = summarise(od, "band")
    db["freight_per_item"] = od.groupby("band", observed=True)["freight"].sum() / od.groupby("band", observed=True)["n_items"].sum()
    show(db[["orders", "aov", "freight_per_item", "freight_pct", "median_days", "late_pct", "avg_score"]])
    say(f"Excluded (missing or out-of-Brazil coordinates): {len(orders) - len(od):,} orders")

    say("\n== 5c. How much each state buys from its own sellers (ranked states) ==")
    ss = ranked[["orders", "median_days", "freight_pct"]].copy()
    ss["same_state_pct"] = 100 * orders.assign(s=orders["route"] == "same state").groupby("state")["s"].mean()
    show(ss.sort_values("same_state_pct", ascending=False))
    say(f"Rank correlation, same-state % vs median days: {spearman(ss['same_state_pct'], ss['median_days']):.2f} "
        f"| vs freight %: {spearman(ss['same_state_pct'], ss['freight_pct']):.2f}")

    # ---------- 6. cities ----------
    say(f"\n== 6. Cities (state + city; ranked with {MIN_ORDERS}+ orders) ==")
    ct = summarise(orders, ["state", "city"])
    ct["rev_share_pct"] = 100 * ct["revenue"] / total_rev
    big = ct[ct["orders"] >= MIN_ORDERS]
    say(f"Ranked cities: {len(big)} | {100 * big['orders'].sum() / len(orders):.1f}% of orders, "
        f"{100 * big['revenue'].sum() / total_rev:.1f}% of revenue")
    say("-- Top 15 by revenue")
    show(big.sort_values("revenue", ascending=False).head(15)[["orders", "revenue", "rev_share_pct", "aov", "median_days", "late_pct", "avg_score"]])
    say("-- 10 most often late")
    show(big.sort_values("late_pct", ascending=False).head(10)[["orders", "median_days", "late_pct", "avg_score"]])
    say("-- 10 lowest review scores")
    show(big.sort_values("avg_score").head(10)[["orders", "late_pct", "avg_score", "low_score_pct"]])


if __name__ == "__main__":
    try:
        main()
    finally:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nSaved: {OUT}")
