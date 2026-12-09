"""Final customer retention analysis for Module 5 - Customer Behaviour. Read-only.

Reuses the SQL and helpers in src/retention_analysis.py WITHOUT changing that file, and:
  * fixes the observation cutoff at 2018-08-21 23:59:59 (thin data tail after that date)
  * adds R2c: 90- vs 180-day retention on the SAME 180-day-eligible customers
  * adds difference-vs-reference columns (95% CI) to Q3a-Q3c and a headline comparison table
  * adds independent checks: cutoff, eligibility, duplicates, revenue reconciliation

Usage (from the project root):
    venv\\Scripts\\python.exe src\\retention_final.py
Only runs SELECT queries; MySQL stops each one after 60 seconds.
"""
from __future__ import annotations

import math
import sys
import time
from datetime import datetime, timedelta

import pandas as pd
from sqlalchemy import text

import retention_analysis as ra
from db_utils import get_engine

CUTOFF = datetime(2018, 8, 21, 23, 59, 59)
EARLIER_R1 = {"original": 2888, "1day": 2040, "7day": 1879, "consec1day": 2038}
PROVISIONAL_ELIGIBLE = {90: 77568, 180: 58101}   # earlier run with data end 2018-09-03
ORDERS_AFTER_CUTOFF = 684                        # D1: revenue orders 2018-08-22 .. 2018-09-03

R2C_SQL = """
SELECT COUNT(*) AS customers,
       SUM(CASE WHEN first_ts + INTERVAL 180 DAY <= :data_end THEN 1 ELSE 0 END) AS eligible_90,
       SUM(CASE WHEN first_ts + INTERVAL 180 DAY <= :data_end
                 AND next_genuine_ts <= first_ts + INTERVAL 90 DAY THEN 1 ELSE 0 END) AS returned_90,
       SUM(CASE WHEN first_ts + INTERVAL 180 DAY <= :data_end THEN 1 ELSE 0 END) AS eligible_180,
       SUM(CASE WHEN first_ts + INTERVAL 180 DAY <= :data_end
                 AND next_genuine_ts <= first_ts + INTERVAL 180 DAY THEN 1 ELSE 0 END) AS returned_180
FROM cust
"""

C_SQL = """
SELECT SUM(CASE WHEN first_ts <= DATE_SUB(:data_end, INTERVAL 90 DAY)  THEN 1 ELSE 0 END) AS elig90_independent,
       SUM(CASE WHEN first_ts <= DATE_SUB(:data_end, INTERVAL 180 DAY) THEN 1 ELSE 0 END) AS elig180_independent,
       MAX(CASE WHEN first_ts + INTERVAL 90 DAY  <= :data_end THEN first_ts END) AS latest_first_elig90,
       MAX(CASE WHEN first_ts + INTERVAL 180 DAY <= :data_end THEN first_ts END) AS latest_first_elig180,
       MIN(CASE WHEN first_ts + INTERVAL 90 DAY  >  :data_end THEN first_ts END) AS earliest_first_inelig90,
       SUM(CASE WHEN first_ts + INTERVAL 90 DAY <= :data_end
                 AND next_genuine_ts <= first_ts + INTERVAL 90 DAY
                 AND next_genuine_ts > :data_end THEN 1 ELSE 0 END) AS returns90_after_cutoff,
       SUM(CASE WHEN first_ts + INTERVAL 180 DAY <= :data_end
                 AND next_genuine_ts <= first_ts + INTERVAL 180 DAY
                 AND next_genuine_ts > :data_end THEN 1 ELSE 0 END) AS returns180_after_cutoff,
       (SELECT COUNT(*) FROM ro WHERE ts > :data_end) AS revenue_orders_after_cutoff
FROM cust
"""

V2_SQL = """
SELECT (SELECT COUNT(DISTINCT customer_unique_id) FROM cust) AS distinct_customers_cust,
       (SELECT COUNT(DISTINCT customer_unique_id) FROM fo)   AS distinct_customers_first_order,
       (SELECT COUNT(DISTINCT first_order_id) FROM cust)     AS distinct_first_orders,
       (SELECT COUNT(DISTINCT c.customer_unique_id)
          FROM customers c JOIN orders o ON o.customer_id = c.customer_id
         WHERE o.is_revenue_order)                           AS distinct_customers_direct,
       (SELECT COUNT(*) FROM orders WHERE is_revenue_order)  AS revenue_orders_direct,
       (SELECT SUM(oi.price)
          FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
         WHERE o.is_revenue_order)                           AS revenue_direct
"""

QUERIES = []
for q in ra.QUERIES:
    QUERIES.append(q)
    if q[0] == "R2b":
        QUERIES.append(("R2c", "90- vs 180-day retention, same 180-day-eligible customers", ra.BASE, R2C_SQL))
QUERIES += [
    ("C", "Cutoff and eligibility checks (independent SQL)", ra.BASE, C_SQL),
    ("V2", "Duplicate and revenue reconciliation checks", ra.BASE + ra.FIRST, V2_SQL),
]

# reference group per Q3 table
REFS = {"Q3a": ("delivery_group", "1 on time"),
        "Q3b": ("review_group", "4 score 5"),
        "Q3c": ("first_order_group", "on time / score 3-5")}

# (name, table, column, comparison groups, reference groups) - groups are pooled
HEADLINE = [
    ("late (any) vs on time", "Q3a", "delivery_group",
     ["2 late 1-3 days", "3 late 4-7 days", "4 late 8+ days"], ["1 on time"]),
    ("score 1-2 vs score 4-5", "Q3b", "review_group", ["1 score 1-2"], ["3 score 4", "4 score 5"]),
    ("on-time only: score 1-2 vs 3-5", "Q3c", "first_order_group",
     ["on time / score 1-2"], ["on time / score 3-5"]),
    ("late only: score 1-2 vs 3-5", "Q3c", "first_order_group",
     ["late / score 1-2"], ["late / score 3-5"]),
    ("score 3-5 only: late vs on time", "Q3c", "first_order_group",
     ["late / score 3-5"], ["on time / score 3-5"]),
]


def diff_ci(k: int, n: int, k0: int, n0: int) -> tuple[float, str]:
    """Difference in percentage points (group minus reference) with a Wald 95% CI."""
    p, p0 = k / n, k0 / n0
    se = math.sqrt(p * (1 - p) / n + p0 * (1 - p0) / n0)
    d = 100 * (p - p0)
    return round(d, 2), f"{d - 196 * se:.2f} to {d + 196 * se:.2f}"


def add_comparison(df: pd.DataFrame, col: str, ref: str) -> pd.DataFrame:
    base = df[df[col] == ref]
    if base.empty:
        return df
    b = base.iloc[0]
    for d in ra.WINDOWS:
        k0, n0 = int(b[f"returned_{d}"]), int(b[f"eligible_{d}"])
        diffs, cis = [], []
        for label, k, n in zip(df[col], df[f"returned_{d}"], df[f"eligible_{d}"]):
            if label == ref:
                diffs.append(0.0)
                cis.append("reference")
            elif n == 0 or n0 == 0:
                diffs.append(None)
                cis.append("n/a")
            else:
                dpp, ci = diff_ci(int(k), int(n), k0, n0)
                diffs.append(dpp)
                cis.append(ci)
        df[f"diff_pp_{d}"] = diffs
        df[f"diff_ci95_{d}"] = cis
    return df


def print_summaries(r: dict[str, pd.DataFrame]) -> None:
    c = r["R2c"].iloc[0]
    n, k90, k180 = int(c["eligible_180"]), int(c["returned_90"]), int(c["returned_180"])
    print("\n=== S1. Same customers: 90 vs 180 days")
    if n and k180:
        extra = k180 - k90
        print(f"  Customers with the full 180-day window: {n:,}")
        print(f"  Returned within 90 days : {k90:,} ({100 * k90 / n:.2f}%, CI {ra.wilson(k90, n)})")
        print(f"  Returned within 180 days: {k180:,} ({100 * k180 / n:.2f}%, CI {ra.wilson(k180, n)})")
        print(f"  First genuine return in days 91-180: {extra:,} "
              f"(+{100 * extra / n:.2f} pp; {100 * extra / k180:.1f}% of 180-day returners)")
    print("\n=== S2. Headline comparisons (pooled groups; diff = group minus reference; Wald 95% CI)")
    rows = []
    for name, key, col, grp, ref in HEADLINE:
        df = r[key]
        g, b = df[df[col].isin(grp)], df[df[col].isin(ref)]
        row = {"comparison": name}
        for d in ra.WINDOWS:
            ng, kg = int(g[f"eligible_{d}"].sum()), int(g[f"returned_{d}"].sum())
            nb, kb = int(b[f"eligible_{d}"].sum()), int(b[f"returned_{d}"].sum())
            row[f"n_{d}"] = f"{ng:,} vs {nb:,}"
            row[f"returned_{d}"] = f"{kg:,} vs {kb:,}"
            if ng and nb:
                dpp, ci = diff_ci(kg, ng, kb, nb)
                row[f"rate_{d}"] = f"{100 * kg / ng:.2f}% vs {100 * kb / nb:.2f}%"
                row[f"diff_pp_{d}"] = dpp
                row[f"ci95_{d}"] = ci
            else:
                row[f"rate_{d}"], row[f"diff_pp_{d}"], row[f"ci95_{d}"] = "n/a", None, "n/a"
        rows.append(row)
    print(pd.DataFrame(rows).to_string(index=False))


def extra_checks(r: dict[str, pd.DataFrame], data_end: datetime, last_rev: datetime) -> int:
    v2, c, a, s = r["V2"].iloc[0], r["C"].iloc[0], r["R2a"].iloc[0], r["R2c"].iloc[0]
    r1 = dict(zip(r["R1"]["def_key"], r["R1"]["repeat_customers"]))
    n = ra.KNOWN_CUSTOMERS
    checks = [
        ("cutoff used = 2018-08-21 23:59:59", data_end == CUTOFF),
        ("cutoff is before the last revenue purchase (tail excluded)", CUTOFF < last_rev),
        (f"revenue orders after cutoff = {ORDERS_AFTER_CUTOFF} (matches D1)",
         int(c["revenue_orders_after_cutoff"]) == ORDERS_AFTER_CUTOFF),
        ("eligible_90 = independent count", int(a["eligible_90"]) == int(c["elig90_independent"])),
        ("eligible_180 = independent count", int(a["eligible_180"]) == int(c["elig180_independent"])),
        ("latest eligible first purchase (90d) <= cutoff - 90 days",
         c["latest_first_elig90"] <= CUTOFF - timedelta(days=90)),
        ("latest eligible first purchase (180d) <= cutoff - 180 days",
         c["latest_first_elig180"] <= CUTOFF - timedelta(days=180)),
        ("earliest ineligible first purchase (90d) > cutoff - 90 days",
         c["earliest_first_inelig90"] > CUTOFF - timedelta(days=90)),
        ("no counted 90d return falls after the cutoff", int(c["returns90_after_cutoff"]) == 0),
        ("no counted 180d return falls after the cutoff", int(c["returns180_after_cutoff"]) == 0),
        ("eligible_90 below provisional run (77,568)", int(a["eligible_90"]) < PROVISIONAL_ELIGIBLE[90]),
        ("eligible_180 below provisional run (58,101)", int(a["eligible_180"]) < PROVISIONAL_ELIGIBLE[180]),
        ("R2c cohort = R2a 180-day eligible", int(s["eligible_180"]) == int(a["eligible_180"])),
        ("R2c 180-day returns = R2a 180-day returns", int(s["returned_180"]) == int(a["returned_180"])),
        ("R2c 90-day returns <= R2c 180-day returns", int(s["returned_90"]) <= int(s["returned_180"])),
        ("R2c 90-day returns <= R2a 90-day returns", int(s["returned_90"]) <= int(a["returned_90"])),
        ("distinct customers: base = first-order table = direct = 94,990",
         int(v2["distinct_customers_cust"]) == int(v2["distinct_customers_first_order"])
         == int(v2["distinct_customers_direct"]) == n),
        ("distinct first orders = 94,990 (exactly one per customer)", int(v2["distinct_first_orders"]) == n),
        ("revenue orders, direct count = 98,207", int(v2["revenue_orders_direct"]) == ra.KNOWN_ORDERS),
        ("revenue, direct SUM(order_items.price) = 13,494,400.74", v2["revenue_direct"] == ra.KNOWN_REVENUE),
    ]
    for k, val in EARLIER_R1.items():
        checks.append((f"R1 {k} unchanged = {val:,}", int(r1[k]) == val))
    for name, key, col, grp, ref in HEADLINE:
        checks.append((f"headline groups present: {name}", set(grp + ref) <= set(r[key][col])))
    print("\n=== CHECKS (Module 5 additions)")
    failed = 0
    for name, ok in checks:
        failed += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print(f"\n{len(checks) - failed} of {len(checks)} additional checks passed.")
    return failed


def main() -> None:
    if len(sys.argv) > 1:
        sys.exit("This script uses a fixed cutoff (2018-08-21 23:59:59); run it without arguments.")
    pd.set_option("display.width", 400)
    pd.set_option("display.max_columns", 60)
    pd.set_option("display.max_rows", 500)
    engine = get_engine()
    results: dict[str, pd.DataFrame] = {}
    with engine.connect() as conn:
        version, db, user = conn.execute(text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one()
        print(f"Connected: MySQL {version} | database={db} | user={user}")
        print(f"Run at {datetime.now():%Y-%m-%d %H:%M:%S}")
        conn.execute(text("SET SESSION max_execution_time = 60000"))
        last_rev, last_any = conn.execute(text(
            "SELECT MAX(order_purchase_timestamp), (SELECT MAX(order_purchase_timestamp) FROM orders) "
            "FROM orders WHERE is_revenue_order")).one()
        print(f"Last purchase, revenue orders: {last_rev} | last purchase, any order: {last_any}")
        print(f"Observation cutoff (fixed): {CUTOFF}", flush=True)
        for key, title, prefix, sql in QUERIES:
            print(f"\n=== {key}. {title}", flush=True)
            t0 = time.perf_counter()
            full_sql = prefix + sql
            params = {"data_end": CUTOFF} if ":data_end" in full_sql else None
            df = pd.read_sql(text(full_sql), conn, params=params, coerce_float=False)
            df = ra.add_rates(ra.to_int(df))
            if key == "R2b":
                for d in ra.WINDOWS:
                    df[f"pct_eligible_{d}"] = [round(100 * e / c, 1) if c else None
                                               for e, c in zip(df[f"eligible_{d}"], df["customers"])]
            if key in REFS:
                df = add_comparison(df, *REFS[key])
            results[key] = df
            print(df.to_string(index=False))
            print(f"({time.perf_counter() - t0:.1f} s)", flush=True)
        conn.rollback()
    print_summaries(results)
    failed = ra.run_checks(results)
    failed += extra_checks(results, CUTOFF, last_rev)
    print(f"\nOVERALL: {'ALL CHECKS PASSED' if failed == 0 else f'{failed} CHECK(S) FAILED'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()