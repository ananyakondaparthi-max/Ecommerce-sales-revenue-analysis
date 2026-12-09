"""Customer retention checks for Olist (Module 3b). Read-only.

Usage (from the project root):
    venv\\Scripts\\python.exe src\\retention_analysis.py
    venv\\Scripts\\python.exe src\\retention_analysis.py "2018-08-29 23:59:59"   (optional manual data end)

Customer = customer_unique_id. Purchase = order with is_revenue_order = TRUE.
Genuine return = a purchase at least 1 day (86,400 s) after the customer's first purchase.
Revenue = SUM(order_items.price) without freight, summed per order BEFORE any join.
Only runs SELECT queries; MySQL stops each one after 60 seconds.
"""
from __future__ import annotations

import math
import sys
import time
from datetime import datetime
from decimal import Decimal

import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

KNOWN_ORDERS = 98207
KNOWN_CUSTOMERS = 94990
KNOWN_REPEAT = 2888
KNOWN_REVENUE = Decimal("13494400.74")
KNOWN_REPEAT_REVENUE = Decimal("750496.42")
WINDOWS = (90, 180)

BASE = """
WITH order_rev AS (            -- one row per order, item revenue without freight
  SELECT order_id, SUM(price) AS item_revenue
  FROM order_items
  GROUP BY order_id
),
ro AS (                        -- one row per revenue order
  SELECT o.order_id, c.customer_unique_id, o.order_purchase_timestamp AS ts,
         COALESCE(r.item_revenue, 0) AS item_revenue
  FROM orders o
  JOIN customers c      ON c.customer_id = o.customer_id
  LEFT JOIN order_rev r ON r.order_id    = o.order_id
  WHERE o.is_revenue_order
),
seq AS (                       -- order sequence, first purchase time, gap to previous order
  SELECT customer_unique_id, order_id, ts, item_revenue,
         ROW_NUMBER() OVER w AS rn,
         MIN(ts) OVER (PARTITION BY customer_unique_id) AS first_ts,
         TIMESTAMPDIFF(SECOND, LAG(ts) OVER w, ts) AS gap_s
  FROM ro
  WINDOW w AS (PARTITION BY customer_unique_id ORDER BY ts, order_id)
),
cust AS (                      -- one row per customer_unique_id
  SELECT customer_unique_id,
         COUNT(*)                                       AS n_orders,
         SUM(item_revenue)                              AS revenue,
         MIN(ts)                                        AS first_ts,
         TIMESTAMPDIFF(SECOND, MIN(ts), MAX(ts))        AS span_s,
         MAX(gap_s)                                     AS max_gap_s,
         SUM(CASE WHEN ts = first_ts THEN 1 ELSE 0 END) AS n_first_ts_orders,
         MIN(CASE WHEN rn >= 2 THEN ts END)             AS second_ts,
         MIN(CASE WHEN TIMESTAMPDIFF(SECOND, first_ts, ts) >= 86400 THEN ts END) AS next_genuine_ts,
         MAX(CASE WHEN rn = 1 THEN order_id END)        AS first_order_id
  FROM seq
  GROUP BY customer_unique_id
)
"""

FIRST = """,
rv AS (                        -- latest review per order
  SELECT order_id, review_score,
         ROW_NUMBER() OVER (PARTITION BY order_id
                            ORDER BY review_answer_timestamp DESC, review_creation_date DESC, review_id DESC) AS rn
  FROM order_reviews
),
fo AS (                        -- one row per customer, attributes of the first order
  SELECT c.customer_unique_id, c.first_ts, c.next_genuine_ts,
         CASE WHEN o.order_delivered_customer_date IS NULL THEN '5 not delivered'
              WHEN DATEDIFF(o.order_delivered_customer_date, o.order_estimated_delivery_date) <= 0 THEN '1 on time'
              WHEN DATEDIFF(o.order_delivered_customer_date, o.order_estimated_delivery_date) <= 3 THEN '2 late 1-3 days'
              WHEN DATEDIFF(o.order_delivered_customer_date, o.order_estimated_delivery_date) <= 7 THEN '3 late 4-7 days'
              ELSE '4 late 8+ days' END AS delivery_group,
         CASE WHEN rv.review_score IS NULL THEN '5 no review'
              WHEN rv.review_score <= 2    THEN '1 score 1-2'
              WHEN rv.review_score = 3     THEN '2 score 3'
              WHEN rv.review_score = 4     THEN '3 score 4'
              ELSE '4 score 5' END AS review_group
  FROM cust c
  JOIN orders o  ON o.order_id = c.first_order_id
  LEFT JOIN rv   ON rv.order_id = c.first_order_id AND rv.rn = 1
)
"""


def win_cols(any_return: bool = False) -> str:
    """Eligible / returned counts per window. Eligible = full window observed before the data end."""
    cols = ["COUNT(*) AS customers"]
    for d in WINDOWS:
        elig = f"first_ts + INTERVAL {d} DAY <= :data_end"
        cols.append(f"SUM(CASE WHEN {elig} THEN 1 ELSE 0 END) AS eligible_{d}")
        cols.append(f"SUM(CASE WHEN {elig} AND next_genuine_ts <= first_ts + INTERVAL {d} DAY "
                    f"THEN 1 ELSE 0 END) AS returned_{d}")
        if any_return:
            cols.append(f"SUM(CASE WHEN {elig} AND second_ts <= first_ts + INTERVAL {d} DAY "
                        f"THEN 1 ELSE 0 END) AS returned_any_{d}")
    return ",\n       ".join(cols)


R1_DEFS = [
    ("original",   "2+ purchases, any timing",                 "n_orders >= 2"),
    ("1day",       "2+ purchases at least 1 day apart",        "span_s >= 86400"),
    ("7day",       "2+ purchases at least 7 days apart",       "span_s >= 604800"),
    ("consec1day", "sensitivity - a consecutive gap of 1+ day", "max_gap_s >= 86400"),
]
R1_SQL = "\nUNION ALL\n".join(
    f"SELECT '{k}' AS def_key, '{label}' AS definition, "
    f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END) AS repeat_customers, COUNT(*) AS customers, "
    f"ROUND(100 * SUM(CASE WHEN {cond} THEN 1 ELSE 0 END) / COUNT(*), 2) AS pct_customers, "
    f"SUM(CASE WHEN {cond} THEN revenue ELSE 0 END) AS repeat_revenue, "
    f"ROUND(100 * SUM(CASE WHEN {cond} THEN revenue ELSE 0 END) / SUM(revenue), 2) AS pct_revenue "
    f"FROM cust"
    for k, label, cond in R1_DEFS
)

CROSS_GROUP = """CONCAT(CASE delivery_group WHEN '1 on time' THEN 'on time'
                                    WHEN '5 not delivered' THEN 'not delivered'
                                    ELSE 'late' END,
              ' / ',
              CASE review_group WHEN '1 score 1-2' THEN 'score 1-2'
                                WHEN '5 no review' THEN 'no review'
                                ELSE 'score 3-5' END)"""

# (key, title, prefix, SQL)
QUERIES = [
    ("D1", "Revenue orders on the last 21 purchase dates (tail check)", "", """
SELECT DATE(order_purchase_timestamp) AS purchase_date, COUNT(*) AS revenue_orders
FROM orders WHERE is_revenue_order
GROUP BY purchase_date ORDER BY purchase_date DESC LIMIT 21
"""),
    ("V", "Validation of the customer base", BASE + FIRST, """
SELECT (SELECT COUNT(*) FROM ro)                                       AS ro_rows,
       (SELECT COUNT(*) FROM cust)                                     AS customers,
       (SELECT SUM(n_orders) FROM cust)                                AS cust_orders,
       (SELECT SUM(revenue) FROM cust)                                 AS cust_revenue,
       (SELECT COUNT(*) FROM cust WHERE n_orders >= 2)                 AS repeat_original,
       (SELECT COUNT(*) FROM cust WHERE next_genuine_ts IS NOT NULL)   AS customers_with_genuine_return,
       (SELECT COUNT(*) FROM cust WHERE n_first_ts_orders > 1)         AS customers_with_split_first_purchase,
       (SELECT COUNT(*) FROM fo)                                       AS first_order_rows,
       (SELECT COUNT(*) FROM (SELECT order_id FROM order_reviews
                              GROUP BY order_id HAVING COUNT(*) > 1) t) AS orders_with_2plus_reviews
"""),
    ("R1", "Adjusted repeat purchase rate", BASE, R1_SQL),
    ("R2a", "Fixed-window retention, overall", BASE, f"""
SELECT {win_cols(True)}
FROM cust
"""),
    ("R2b", "Fixed-window retention by first-purchase quarter", BASE, f"""
SELECT CONCAT(YEAR(first_ts), '-Q', QUARTER(first_ts)) AS first_quarter,
       {win_cols(True)}
FROM cust GROUP BY first_quarter ORDER BY first_quarter
"""),
    ("Q3a", "Retention by first-order delivery lateness", BASE + FIRST, f"""
SELECT delivery_group,
       {win_cols()}
FROM fo GROUP BY delivery_group ORDER BY delivery_group
"""),
    ("Q3b", "Retention by first-order review score", BASE + FIRST, f"""
SELECT review_group,
       {win_cols()}
FROM fo GROUP BY review_group ORDER BY review_group
"""),
    ("Q3c", "Retention by first-order lateness x review", BASE + FIRST, f"""
SELECT {CROSS_GROUP} AS first_order_group,
       {win_cols()}
FROM fo GROUP BY first_order_group ORDER BY first_order_group
"""),
]


def to_int(df: pd.DataFrame) -> pd.DataFrame:
    """MySQL returns SUM() as DECIMAL; convert whole-number count columns to int."""
    for col in df.columns:
        vals = list(df[col])
        if (vals and "pct" not in col and "revenue" not in col
                and all(isinstance(x, Decimal) and x == x.to_integral_value() for x in vals)):
            df[col] = [int(x) for x in vals]
    return df


def wilson(k: int, n: int, z: float = 1.96) -> str:
    """95% Wilson confidence interval for a proportion, in percent."""
    if n == 0:
        return "n/a"
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return f"{100 * (c - m) / d:.2f}-{100 * (c + m) / d:.2f}"


def add_rates(df: pd.DataFrame) -> pd.DataFrame:
    for d in WINDOWS:
        e = f"eligible_{d}"
        if e not in df:
            continue
        for ret in (f"returned_{d}", f"returned_any_{d}"):
            if ret in df:
                df[f"pct_{ret}"] = [round(100 * k / n, 2) if n else None for k, n in zip(df[ret], df[e])]
        df[f"ci95_{d}"] = [wilson(k, n) for k, n in zip(df[f"returned_{d}"], df[e])]
    return df


def run_checks(r: dict[str, pd.DataFrame]) -> int:
    v = r["V"].iloc[0]
    n = int(v["customers"])
    r1 = dict(zip(r["R1"]["def_key"], r["R1"]["repeat_customers"]))
    r1_rev = dict(zip(r["R1"]["def_key"], r["R1"]["repeat_revenue"]))
    a = r["R2a"].iloc[0]
    checks = [
        ("revenue orders = 98,207",                               int(v["ro_rows"]) == KNOWN_ORDERS),
        ("orders summed over customers = 98,207",                 int(v["cust_orders"]) == KNOWN_ORDERS),
        ("customers = 94,990",                                    n == KNOWN_CUSTOMERS),
        ("revenue summed over customers = 13,494,400.74",         v["cust_revenue"] == KNOWN_REVENUE),
        ("first-order rows = customers (review join adds no rows)", int(v["first_order_rows"]) == n),
        ("R1 original repeat customers = 2,888",                  r1["original"] == KNOWN_REPEAT),
        ("R1 original repeat revenue = 750,496.42",               r1_rev["original"] == KNOWN_REPEAT_REVENUE),
        ("R1 7-day <= 1-day <= original",                         r1["7day"] <= r1["1day"] <= r1["original"]),
        ("R1 consecutive-gap version <= span version",            r1["consec1day"] <= r1["1day"]),
        ("R1 1-day = customers with a purchase 1+ day after first", r1["1day"] == int(v["customers_with_genuine_return"])),
        ("R2a covers all customers",                              int(a["customers"]) == n),
        ("R2a eligible_180 <= eligible_90",                       a["eligible_180"] <= a["eligible_90"]),
    ]
    for d in WINDOWS:
        checks.append((f"R2a {d}d returned <= returned_any <= eligible",
                       a[f"returned_{d}"] <= a[f"returned_any_{d}"] <= a[f"eligible_{d}"]))
        checks.append((f"R2a {d}d returned <= 1-day repeat customers", a[f"returned_{d}"] <= r1["1day"]))
    for key in ("R2b", "Q3a", "Q3b", "Q3c"):
        cols = ["customers"] + [f"{p}_{d}" for d in WINDOWS for p in ("eligible", "returned")]
        if key == "R2b":
            cols += [f"returned_any_{d}" for d in WINDOWS]
        for c in cols:
            checks.append((f"{key} {c} adds up to R2a", int(r[key][c].sum()) == int(a[c])))
    print("\n=== CHECKS")
    failed = 0
    for name, ok in checks:
        failed += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print(f"\n{len(checks) - failed} of {len(checks)} checks passed.")
    return failed


def main() -> None:
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 50)
    pd.set_option("display.max_rows", 500)
    engine = get_engine()
    results: dict[str, pd.DataFrame] = {}
    with engine.connect() as conn:
        version, db, user = conn.execute(text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one()
        print(f"Connected: MySQL {version} | database={db} | user={user}", flush=True)
        conn.execute(text("SET SESSION max_execution_time = 60000"))  # 60 s per SELECT
        last_rev, last_any = conn.execute(text(
            "SELECT MAX(order_purchase_timestamp), (SELECT MAX(order_purchase_timestamp) FROM orders) "
            "FROM orders WHERE is_revenue_order")).one()
        manual = len(sys.argv) > 1
        data_end = datetime.fromisoformat(sys.argv[1]) if manual else last_rev
        print(f"Last purchase, revenue orders: {last_rev} | last purchase, any order: {last_any}")
        print(f"Data end used for eligibility: {data_end} "
              f"({'manual override' if manual else 'last revenue-order purchase'})", flush=True)
        for key, title, prefix, sql in QUERIES:
            print(f"\n=== {key}. {title}", flush=True)
            t0 = time.perf_counter()
            full_sql = prefix + sql
            params = {"data_end": data_end} if ":data_end" in full_sql else None
            df = pd.read_sql(text(full_sql), conn, params=params, coerce_float=False)
            df = add_rates(to_int(df))
            results[key] = df
            print(df.to_string(index=False))
            print(f"({time.perf_counter() - t0:.1f} s)", flush=True)
        conn.rollback()  # nothing was changed; ends the read transaction cleanly
    sys.exit(1 if run_checks(results) else 0)


if __name__ == "__main__":
    main()