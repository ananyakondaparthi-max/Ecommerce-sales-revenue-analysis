"""Customer purchasing behaviour for Olist (Module 3). Read-only.

Usage (from the project root):
    venv\\Scripts\\python.exe src\\customer_analysis.py

Customer = customer_unique_id. Purchase = order with is_revenue_order = TRUE.
Revenue = SUM(order_items.price) without freight, summed per order BEFORE any
join to customers, so joins cannot duplicate revenue.
Only runs SELECT queries; MySQL stops each one after 60 seconds.
"""
from __future__ import annotations

import sys
import time
from decimal import Decimal

import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

KNOWN_REVENUE = Decimal("13494400.74")  # from the earlier KPI run (query B)
KNOWN_ORDERS = 98207

BASE = """
WITH order_rev AS (            -- one row per order: item revenue without freight
  SELECT order_id, SUM(price) AS item_revenue
  FROM order_items
  GROUP BY order_id
),
ro AS (                        -- one row per revenue order
  SELECT o.order_id, c.customer_unique_id, c.customer_state, o.order_purchase_timestamp,
         COALESCE(r.item_revenue, 0) AS item_revenue
  FROM orders o
  JOIN customers c      ON c.customer_id = o.customer_id
  LEFT JOIN order_rev r ON r.order_id    = o.order_id
  WHERE o.is_revenue_order
),
cust AS (                      -- one row per customer_unique_id
  SELECT customer_unique_id,
         COUNT(*)                      AS n_orders,
         SUM(item_revenue)             AS revenue,
         MIN(order_purchase_timestamp) AS first_purchase,
         CASE WHEN COUNT(*) = 1 THEN 'one-time' ELSE 'repeat' END            AS customer_type,
         CASE WHEN COUNT(*) >= 4 THEN '4+' ELSE CAST(COUNT(*) AS CHAR) END AS order_bucket
  FROM ro
  GROUP BY customer_unique_id
)
"""

GAPS = """,
gaps AS (                      -- one row per revenue order; gap to the same customer's previous one
  SELECT customer_unique_id,
         ROW_NUMBER() OVER w AS seq,
         TIMESTAMPDIFF(SECOND, LAG(order_purchase_timestamp) OVER w, order_purchase_timestamp) / 86400
             AS gap_days
  FROM ro
  WINDOW w AS (PARTITION BY customer_unique_id ORDER BY order_purchase_timestamp, order_id)
)
"""

# (key, title, needs GAPS, SQL appended after BASE)
QUERIES = [
    ("V0", "Validation against base tables", False, """
SELECT
  (SELECT COUNT(*) FROM orders WHERE is_revenue_order)          AS base_revenue_orders,
  (SELECT COUNT(*) FROM ro)                                     AS ro_rows,
  (SELECT SUM(n_orders) FROM cust)                              AS cust_orders,
  (SELECT SUM(items_total) FROM orders WHERE is_revenue_order)  AS base_items_total,
  (SELECT SUM(oi.price) FROM order_items oi
     JOIN orders o ON o.order_id = oi.order_id
    WHERE o.is_revenue_order)                                   AS base_item_prices,
  (SELECT SUM(revenue) FROM cust)                               AS cust_revenue,
  (SELECT COUNT(DISTINCT customer_unique_id) FROM ro)           AS ro_unique_customers,
  (SELECT COUNT(*) FROM cust)                                   AS cust_rows,
  (SELECT COUNT(*) FROM ro WHERE item_revenue = 0)              AS revenue_orders_without_items,
  (SELECT COUNT(*) FROM (SELECT customer_unique_id FROM ro GROUP BY customer_unique_id
                         HAVING COUNT(DISTINCT customer_state) > 1) t) AS customers_in_2plus_states
"""),
    ("Q1", "Unique customers", False, """
SELECT (SELECT COUNT(*) FROM customers)                            AS customer_id_rows,
       (SELECT COUNT(DISTINCT customer_unique_id) FROM customers)  AS unique_customers_all_orders,
       (SELECT COUNT(*) FROM cust)                                 AS unique_customers_revenue_orders
"""),
    ("Q2", "One-time vs repeat customers (revenue orders)", False, """
SELECT customer_type, COUNT(*) AS customers,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_customers
FROM cust GROUP BY customer_type ORDER BY customer_type
"""),
    ("Q2b", "Sensitivity: one-time vs repeat on ALL orders (incl. canceled)", False, """
SELECT CASE WHEN n = 1 THEN 'one-time' ELSE 'repeat' END AS customer_type,
       COUNT(*) AS customers,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_customers
FROM (SELECT c.customer_unique_id, COUNT(*) AS n
      FROM orders o JOIN customers c ON c.customer_id = o.customer_id
      GROUP BY c.customer_unique_id) t
GROUP BY customer_type ORDER BY customer_type
"""),
    ("Q4", "Customers by number of orders", False, """
SELECT n_orders, COUNT(*) AS customers,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 3) AS pct_customers,
       SUM(n_orders) AS orders
FROM cust GROUP BY n_orders ORDER BY n_orders
"""),
    ("Q5", "Average orders per customer", False, """
SELECT COUNT(*) AS customers, SUM(n_orders) AS orders,
       ROUND(SUM(n_orders) / COUNT(*), 4)                       AS avg_orders_per_customer,
       ROUND(AVG(CASE WHEN n_orders > 1 THEN n_orders END), 3)  AS avg_orders_repeat_customers,
       MAX(n_orders)                                            AS max_orders
FROM cust
"""),
    ("Q6a", "Gaps between consecutive purchases: summary", True, """
SELECT COUNT(*)                                                 AS gaps,
       SUM(gap_days = 0)                                        AS same_timestamp,
       SUM(gap_days < 1)                                        AS under_1_day,
       ROUND(MIN(gap_days), 2)                                  AS min_days,
       ROUND(AVG(gap_days), 1)                                  AS avg_days_all,
       ROUND(AVG(CASE WHEN gap_days >= 1 THEN gap_days END), 1) AS avg_days_1plus,
       ROUND(MAX(gap_days), 1)                                  AS max_days,
       ROUND(AVG(CASE WHEN seq = 2 THEN gap_days END), 1)       AS avg_first_to_second
FROM gaps WHERE gap_days IS NOT NULL
"""),
    ("Q6b", "Gaps between consecutive purchases: median", True, """
, g AS (SELECT gap_days FROM gaps WHERE gap_days IS NOT NULL),
r AS (
  SELECT 'all gaps' AS gap_set, gap_days,
         ROW_NUMBER() OVER (ORDER BY gap_days) AS rn, COUNT(*) OVER () AS cnt FROM g
  UNION ALL
  SELECT 'gaps of 1+ day', gap_days,
         ROW_NUMBER() OVER (ORDER BY gap_days), COUNT(*) OVER () FROM g WHERE gap_days >= 1
)
SELECT gap_set, MAX(cnt) AS gaps, ROUND(AVG(gap_days), 1) AS median_days
FROM r WHERE rn IN (FLOOR((cnt + 1) / 2), CEIL((cnt + 1) / 2))
GROUP BY gap_set ORDER BY gap_set
"""),
    ("Q6c", "Gaps between consecutive purchases: buckets", True, """
SELECT CASE WHEN gap_days < 1    THEN '1 under 1 day'
            WHEN gap_days <= 7   THEN '2 1 to 7 days'
            WHEN gap_days <= 30  THEN '3 over 7 to 30 days'
            WHEN gap_days <= 90  THEN '4 over 30 to 90 days'
            WHEN gap_days <= 180 THEN '5 over 90 to 180 days'
            WHEN gap_days <= 365 THEN '6 over 180 to 365 days'
            ELSE                      '7 over 365 days' END AS gap_bucket,
       COUNT(*) AS gaps,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_gaps
FROM gaps WHERE gap_days IS NOT NULL
GROUP BY gap_bucket ORDER BY gap_bucket
"""),
    ("Q7", "Revenue: one-time vs repeat customers", False, """
SELECT customer_type, COUNT(*) AS customers, SUM(n_orders) AS orders,
       SUM(revenue) AS item_revenue,
       ROUND(100 * SUM(revenue) / SUM(SUM(revenue)) OVER (), 2) AS pct_revenue,
       ROUND(SUM(revenue) / COUNT(*), 2)      AS revenue_per_customer,
       ROUND(SUM(revenue) / SUM(n_orders), 2) AS revenue_per_order
FROM cust GROUP BY customer_type ORDER BY customer_type
"""),
    ("Q7b", "Revenue by number of orders (1, 2, 3, 4+)", False, """
SELECT order_bucket, COUNT(*) AS customers, SUM(n_orders) AS orders,
       SUM(revenue) AS item_revenue,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 3)        AS pct_customers,
       ROUND(100 * SUM(revenue) / SUM(SUM(revenue)) OVER (), 2) AS pct_revenue,
       ROUND(SUM(revenue) / COUNT(*), 2)      AS revenue_per_customer,
       ROUND(SUM(revenue) / SUM(n_orders), 2) AS revenue_per_order
FROM cust GROUP BY order_bucket ORDER BY order_bucket
"""),
    ("Q8a", "Customer revenue deciles (1 = highest)", False, """
, ranked AS (
  SELECT revenue, n_orders,
         NTILE(10) OVER (ORDER BY revenue DESC, customer_unique_id) AS decile
  FROM cust
)
SELECT decile, COUNT(*) AS customers,
       MIN(revenue) AS min_revenue, MAX(revenue) AS max_revenue, SUM(revenue) AS revenue,
       ROUND(100 * SUM(revenue) / SUM(SUM(revenue)) OVER (), 2) AS pct_revenue,
       ROUND(100 * AVG(n_orders > 1), 2) AS pct_repeat
FROM ranked GROUP BY decile ORDER BY decile
"""),
    ("Q8b", "Revenue concentration in top customers", False, """
, ranked AS (
  SELECT revenue, NTILE(100) OVER (ORDER BY revenue DESC, customer_unique_id) AS pctile
  FROM cust
),
tot AS (SELECT SUM(revenue) AS t FROM cust)
SELECT 'top 1 percent' AS segment, COUNT(*) AS customers, SUM(revenue) AS revenue,
       ROUND(100 * SUM(revenue) / (SELECT t FROM tot), 2) AS pct_revenue FROM ranked WHERE pctile <= 1
UNION ALL
SELECT 'top 5 percent', COUNT(*), SUM(revenue),
       ROUND(100 * SUM(revenue) / (SELECT t FROM tot), 2) FROM ranked WHERE pctile <= 5
UNION ALL
SELECT 'top 10 percent', COUNT(*), SUM(revenue),
       ROUND(100 * SUM(revenue) / (SELECT t FROM tot), 2) FROM ranked WHERE pctile <= 10
UNION ALL
SELECT 'top 20 percent', COUNT(*), SUM(revenue),
       ROUND(100 * SUM(revenue) / (SELECT t FROM tot), 2) FROM ranked WHERE pctile <= 20
"""),
    ("Q8c", "Customers and revenue by state of first purchase", False, """
, first_state AS (
  SELECT customer_unique_id, customer_state
  FROM (SELECT customer_unique_id, customer_state,
               ROW_NUMBER() OVER (PARTITION BY customer_unique_id
                                  ORDER BY order_purchase_timestamp, order_id) AS rn
        FROM ro) t
  WHERE rn = 1
)
SELECT f.customer_state, COUNT(*) AS customers, SUM(c.revenue) AS item_revenue,
       ROUND(100 * SUM(c.revenue) / SUM(SUM(c.revenue)) OVER (), 2) AS pct_revenue,
       ROUND(SUM(c.revenue) / COUNT(*), 2) AS revenue_per_customer,
       ROUND(100 * AVG(c.n_orders > 1), 2) AS pct_repeat
FROM cust c JOIN first_state f ON f.customer_unique_id = c.customer_unique_id
GROUP BY f.customer_state ORDER BY item_revenue DESC
"""),
    ("Q8d", "Repeat rate by quarter of first purchase", False, """
SELECT CONCAT(YEAR(first_purchase), '-Q', QUARTER(first_purchase)) AS first_purchase_quarter,
       COUNT(*) AS customers,
       ROUND(100 * AVG(n_orders > 1), 2) AS pct_repeat
FROM cust GROUP BY first_purchase_quarter ORDER BY first_purchase_quarter
"""),
]


def tot(df: pd.DataFrame, col: str) -> Decimal:
    return sum((Decimal(str(v)) for v in df[col]), Decimal(0))


def one(df: pd.DataFrame, col: str) -> Decimal:
    return Decimal(str(df[col].iloc[0]))


def run_checks(r: dict[str, pd.DataFrame]) -> int:
    v = r["V0"]
    orders_n, revenue, customers_n = one(v, "base_revenue_orders"), one(v, "base_items_total"), one(v, "cust_rows")
    checks = [
        ("revenue orders = earlier KPI run (98,207)",     orders_n, Decimal(KNOWN_ORDERS)),
        ("revenue = earlier KPI run (13,494,400.74)",     revenue, KNOWN_REVENUE),
        ("revenue orders: base = per-order rows",          orders_n, one(v, "ro_rows")),
        ("revenue orders: base = sum over customers",      orders_n, one(v, "cust_orders")),
        ("revenue: orders.items_total = order_items.price", revenue, one(v, "base_item_prices")),
        ("revenue: base = sum over customers",             revenue, one(v, "cust_revenue")),
        ("customers: distinct ids = customer rows",        one(v, "ro_unique_customers"), customers_n),
        ("Q1 customers = customer rows",                   one(r["Q1"], "unique_customers_revenue_orders"), customers_n),
        ("Q2 one-time + repeat = customers",               tot(r["Q2"], "customers"), customers_n),
        ("Q4 customers add up",                            tot(r["Q4"], "customers"), customers_n),
        ("Q4 orders add up",                               tot(r["Q4"], "orders"), orders_n),
        ("Q5 orders = base",                               one(r["Q5"], "orders"), orders_n),
        ("Q6 gaps = orders - customers",                   one(r["Q6a"], "gaps"), orders_n - customers_n),
        ("Q6c gap buckets add up",                         tot(r["Q6c"], "gaps"), one(r["Q6a"], "gaps")),
        ("Q7 revenue adds up",                             tot(r["Q7"], "item_revenue"), revenue),
        ("Q7 orders add up",                               tot(r["Q7"], "orders"), orders_n),
        ("Q7b revenue adds up",                            tot(r["Q7b"], "item_revenue"), revenue),
        ("Q7b customers add up",                           tot(r["Q7b"], "customers"), customers_n),
        ("Q8a revenue adds up",                            tot(r["Q8a"], "revenue"), revenue),
        ("Q8a customers add up",                           tot(r["Q8a"], "customers"), customers_n),
        ("Q8c revenue adds up",                            tot(r["Q8c"], "item_revenue"), revenue),
        ("Q8c customers add up",                           tot(r["Q8c"], "customers"), customers_n),
        ("Q8d customers add up",                           tot(r["Q8d"], "customers"), customers_n),
    ]
    print("\n=== CHECKS")
    failed = 0
    for name, got, expected in checks:
        ok = got == expected
        failed += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"   got {got}, expected {expected}"))
    print(f"\n{len(checks) - failed} of {len(checks)} checks passed.")
    return failed


def main() -> None:
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", 500)
    engine = get_engine()
    results: dict[str, pd.DataFrame] = {}
    with engine.connect() as conn:
        version, db, user = conn.execute(text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one()
        print(f"Connected: MySQL {version} | database={db} | user={user}", flush=True)
        conn.execute(text("SET SESSION max_execution_time = 60000"))  # 60 s per SELECT
        for key, title, needs_gaps, sql in QUERIES:
            print(f"\n=== {key}. {title}", flush=True)
            t0 = time.perf_counter()
            full_sql = BASE + (GAPS if needs_gaps else "") + sql
            df = pd.read_sql(text(full_sql), conn, coerce_float=False)  # keep exact decimals
            results[key] = df
            print(df.to_string(index=False))
            print(f"({time.perf_counter() - t0:.1f} s)", flush=True)
        conn.rollback()  # nothing was changed; ends the read transaction cleanly
    sys.exit(1 if run_checks(results) else 0)


if __name__ == "__main__":
    main()