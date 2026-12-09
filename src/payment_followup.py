"""Module 6 - Payment Analysis: follow-up checks on the payment profile. SELECT queries only.

Usage (from the project root):
    venv\\Scripts\\python.exe src\\payment_followup.py
"""
from __future__ import annotations

import time
from datetime import datetime

import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

QUERIES = [
    ("F1", "Revenue orders missing items or payments", """
WITH items AS (SELECT order_id, COUNT(*) AS n_items, SUM(price) AS price, SUM(freight_value) AS freight
               FROM order_items GROUP BY order_id),
pay AS (SELECT order_id, COUNT(*) AS n_payments, SUM(payment_value) AS paid
        FROM order_payments GROUP BY order_id)
SELECT o.order_id, o.order_status, o.order_purchase_timestamp,
       i.n_items, i.price, i.freight, p.n_payments, p.paid
FROM orders o
LEFT JOIN items i ON i.order_id = o.order_id
LEFT JOIN pay p ON p.order_id = o.order_id
WHERE o.is_revenue_order AND (i.order_id IS NULL OR p.order_id IS NULL)
ORDER BY o.order_purchase_timestamp"""),

    ("F2", "Instalment corrections made during cleaning", """
SELECT payment_type, payment_installments_original, payment_installments, COUNT(*) AS payment_rows
FROM order_payments
WHERE flag_installments_corrected = 1
GROUP BY payment_type, payment_installments_original, payment_installments"""),

    ("F3", "Zero-value and not_defined payments", """
SELECT p.payment_type, o.order_status, o.is_revenue_order,
       COUNT(*) AS payment_rows, SUM(p.flag_zero_value) AS flagged_zero
FROM order_payments p JOIN orders o ON o.order_id = p.order_id
WHERE p.payment_value = 0 OR p.payment_type = 'not_defined' OR p.flag_zero_value = 1
GROUP BY p.payment_type, o.order_status, o.is_revenue_order"""),

    ("F3b", "Zero-value flag consistency", """
SELECT SUM(flag_zero_value <> (payment_value = 0)) AS flag_mismatch_rows
FROM order_payments"""),

    ("F4", "Reconciliation mismatches by payment pattern (revenue orders)", """
WITH items AS (
  SELECT oi.order_id, SUM(oi.price) AS price, SUM(oi.freight_value) AS freight
  FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
  WHERE o.is_revenue_order GROUP BY oi.order_id),
pay AS (
  SELECT order_id, SUM(payment_value) AS paid, COUNT(*) AS n_payments,
         MAX(payment_type = 'credit_card' AND payment_installments > 1) AS cc_instalments,
         MAX(payment_type = 'voucher') AS has_voucher
  FROM order_payments GROUP BY order_id),
cmp AS (
  SELECT p.paid - (i.price + i.freight) AS diff, p.cc_instalments, p.has_voucher,
         (p.n_payments > 1) AS split_payment
  FROM items i JOIN pay p ON p.order_id = i.order_id)
SELECT CASE WHEN diff > 0.01 THEN 'paid more' WHEN diff < -0.01 THEN 'paid less' ELSE 'match' END AS result,
       cc_instalments, has_voucher, split_payment,
       COUNT(*) AS orders, ROUND(SUM(diff), 2) AS total_diff,
       ROUND(MIN(diff), 2) AS min_diff, ROUND(MAX(diff), 2) AS max_diff
FROM cmp
GROUP BY result, cc_instalments, has_voucher, split_payment
ORDER BY result, cc_instalments, has_voucher, split_payment"""),

    ("F5", "Payment mix, revenue orders only (baseline for the analysis)", """
SELECT p.payment_type, COUNT(*) AS payment_rows, COUNT(DISTINCT p.order_id) AS orders,
       ROUND(SUM(p.payment_value), 2) AS payment_value
FROM order_payments p JOIN orders o ON o.order_id = p.order_id
WHERE o.is_revenue_order
GROUP BY p.payment_type WITH ROLLUP"""),
]


def main() -> None:
    pd.set_option("display.width", 300)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_rows", 200)
    engine = get_engine()
    with engine.connect() as conn:
        version, db = conn.execute(text("SELECT VERSION(), DATABASE()")).one()
        print(f"Connected: MySQL {version} | database={db} | run at {datetime.now():%Y-%m-%d %H:%M:%S}")
        conn.execute(text("SET SESSION max_execution_time = 60000"))
        for key, title, sql in QUERIES:
            print(f"\n=== {key}. {title}", flush=True)
            t0 = time.perf_counter()
            df = pd.read_sql(text(sql), conn, coerce_float=False)
            print(df.to_string(index=False))
            print(f"({time.perf_counter() - t0:.1f} s)", flush=True)
        conn.rollback()


if __name__ == "__main__":
    main()