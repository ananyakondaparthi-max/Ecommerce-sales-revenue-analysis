"""Module 6 - Payment Analysis: read-only profile of order_payments. SELECT queries only.

Usage (from the project root):
    venv\\Scripts\\python.exe src\\payment_profile.py
"""
from __future__ import annotations

import time
from datetime import datetime

import pandas as pd
from sqlalchemy import text

from db_utils import get_engine

QUERIES = [
    ("P0", "order_payments columns", """
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = DATABASE() AND table_name = 'order_payments'
ORDER BY ordinal_position"""),

    ("P1", "Overall profile", """
SELECT COUNT(*) AS payment_rows,
       COUNT(DISTINCT order_id) AS orders_with_payments,
       ROUND(SUM(payment_value), 2) AS total_payment_value,
       MIN(payment_value) AS min_value, MAX(payment_value) AS max_value,
       SUM(payment_value = 0) AS zero_value_rows,
       SUM(payment_value IS NULL) AS null_value_rows,
       MAX(payment_sequential) AS max_sequential,
       MIN(payment_installments) AS min_installments,
       MAX(payment_installments) AS max_installments
FROM order_payments"""),

    ("P2", "By payment type", """
SELECT payment_type,
       COUNT(*) AS payment_rows,
       COUNT(DISTINCT order_id) AS orders,
       ROUND(SUM(payment_value), 2) AS payment_value,
       ROUND(AVG(payment_value), 2) AS avg_value,
       ROUND(AVG(payment_installments), 2) AS avg_installments,
       SUM(payment_installments = 0) AS zero_installment_rows
FROM order_payments
GROUP BY payment_type
ORDER BY payment_rows DESC"""),

    ("P3", "Credit-card instalment distribution", """
SELECT payment_installments, COUNT(*) AS payment_rows,
       ROUND(SUM(payment_value), 2) AS payment_value
FROM order_payments
WHERE payment_type = 'credit_card'
GROUP BY payment_installments
ORDER BY payment_installments"""),

    ("P4", "Payments per order (split payments)", """
SELECT n_payments, COUNT(*) AS orders
FROM (SELECT order_id, COUNT(*) AS n_payments FROM order_payments GROUP BY order_id) t
GROUP BY n_payments
ORDER BY n_payments"""),

    ("P5", "Coverage between orders and payments", """
SELECT
  (SELECT COUNT(*) FROM orders o WHERE o.is_revenue_order
     AND NOT EXISTS (SELECT 1 FROM order_payments p WHERE p.order_id = o.order_id))
     AS revenue_orders_without_payment,
  (SELECT COUNT(DISTINCT p.order_id) FROM order_payments p
     WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.order_id = p.order_id))
     AS payment_orders_not_in_orders,
  (SELECT COUNT(DISTINCT p.order_id) FROM order_payments p
     JOIN orders o ON o.order_id = p.order_id WHERE NOT o.is_revenue_order)
     AS payment_orders_non_revenue"""),

    ("P6", "Reconciliation: payments vs price + freight (revenue orders)", """
WITH items AS (
  SELECT oi.order_id, SUM(oi.price) AS price, SUM(oi.freight_value) AS freight
  FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
  WHERE o.is_revenue_order
  GROUP BY oi.order_id),
pay AS (
  SELECT order_id, SUM(payment_value) AS paid FROM order_payments GROUP BY order_id)
SELECT COUNT(*) AS orders_compared,
       SUM(ABS(i.price + i.freight - p.paid) <= 0.01) AS match_within_1_cent,
       SUM(p.paid - (i.price + i.freight) > 0.01) AS paid_more,
       SUM((i.price + i.freight) - p.paid > 0.01) AS paid_less,
       ROUND(SUM(i.price), 2) AS total_price,
       ROUND(SUM(i.freight), 2) AS total_freight,
       ROUND(SUM(p.paid), 2) AS total_paid,
       ROUND(SUM(p.paid) - SUM(i.price + i.freight), 2) AS total_difference
FROM items i JOIN pay p ON p.order_id = i.order_id"""),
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