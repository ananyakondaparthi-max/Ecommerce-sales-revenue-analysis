"""Delivery performance and review analysis for Olist (Module 3). Read-only.

Usage (from the project root):
    venv\\Scripts\\python.exe src\\run_analysis.py

Only runs SELECT queries. Each query is stopped by MySQL after 60 seconds.
"""
from __future__ import annotations

import time

import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

# Delivered orders with reliable timestamps. Late = delivery DATE after estimated DATE.
DELIVERED = """
WITH d AS (
  SELECT o.order_id, o.purchase_month, o.in_trend_window, c.customer_state,
         TIMESTAMPDIFF(HOUR, o.order_purchase_timestamp, o.order_delivered_customer_date) / 24
             AS delivery_days,
         DATEDIFF(o.order_delivered_customer_date, o.order_estimated_delivery_date)
             AS days_vs_estimate
  FROM orders o
  JOIN customers c USING (customer_id)
  WHERE o.order_status = 'delivered'
    AND o.order_delivered_customer_date IS NOT NULL
    AND NOT o.exclude_from_delivery_stage
)
"""

# (title, SQL, uses the DELIVERED base set)
QUERIES = [
    ("E0. Coverage: delivered orders left out, and why", """
SELECT COUNT(*)                                   AS delivered_status,
       SUM(exclude_from_delivery_stage)           AS excluded_by_flag,
       SUM(order_delivered_customer_date IS NULL) AS missing_delivery_date
FROM orders WHERE order_status = 'delivered'
""", False),
    ("E. Overall delivery summary", """
SELECT COUNT(*)                                   AS orders,
       ROUND(100 * AVG(days_vs_estimate <= 0), 1) AS on_time_pct,
       ROUND(AVG(delivery_days), 1)               AS avg_delivery_days,
       ROUND(AVG(days_vs_estimate), 1)            AS avg_days_vs_estimate
FROM d
""", True),
    ("F. On-time rate by month (trend window)", """
SELECT purchase_month,
       COUNT(*)                                   AS orders,
       ROUND(100 * AVG(days_vs_estimate <= 0), 1) AS on_time_pct,
       ROUND(AVG(delivery_days), 1)               AS avg_delivery_days
FROM d WHERE in_trend_window
GROUP BY purchase_month ORDER BY purchase_month
""", True),
    ("G. By customer state, slowest first", """
SELECT customer_state,
       COUNT(*)                                   AS orders,
       ROUND(AVG(delivery_days), 1)               AS avg_delivery_days,
       ROUND(100 * AVG(days_vs_estimate > 0), 1)  AS late_pct
FROM d
GROUP BY customer_state ORDER BY avg_delivery_days DESC
""", True),
    ("H. Review score by lateness (latest review per order)", """
SELECT CASE WHEN days_vs_estimate <= 0 THEN '1 on time'
            WHEN days_vs_estimate <= 3 THEN '2 late 1-3 days'
            WHEN days_vs_estimate <= 7 THEN '3 late 4-7 days'
            ELSE                            '4 late 8+ days' END AS lateness,
       COUNT(*)                                 AS reviewed_orders,
       ROUND(AVG(r.review_score), 2)            AS avg_score,
       ROUND(100 * AVG(r.review_score <= 2), 1) AS pct_1_2_stars,
       ROUND(100 * AVG(r.review_score = 5), 1)  AS pct_5_stars
FROM d
JOIN order_reviews r ON r.order_id = d.order_id AND r.is_latest_review
GROUP BY lateness ORDER BY lateness
""", True),
]


def main() -> None:
    pd.set_option("display.width", 200)
    engine = get_engine()
    with engine.connect() as conn:
        version, db, user = conn.execute(text("SELECT VERSION(), DATABASE(), CURRENT_USER()")).one()
        print(f"Connected: MySQL {version} | database={db} | user={user}", flush=True)
        conn.execute(text("SET SESSION max_execution_time = 60000"))  # 60 s per SELECT
        for title, sql, uses_base in QUERIES:
            print(f"\n=== {title}", flush=True)
            t0 = time.perf_counter()
            df = pd.read_sql(text((DELIVERED + sql) if uses_base else sql), conn)
            print(df.to_string(index=False))
            print(f"({time.perf_counter() - t0:.1f} s)", flush=True)
        conn.rollback()  # nothing was changed; this just ends the read transaction cleanly


if __name__ == "__main__":
    main()