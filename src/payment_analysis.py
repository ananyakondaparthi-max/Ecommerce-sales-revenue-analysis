"""Module 6 - Payment Analysis. Read-only: SELECT queries only.

Scope: revenue orders with both order items and payments (98,198 orders).
Excluded and listed: 8 revenue orders with payments but no items (915.06 paid) and
1 revenue order with items but no payment (price 134.97).

Usage (from the project root):
    venv\\Scripts\\python.exe src\\payment_analysis.py
"""
from __future__ import annotations

import sys
import time
from datetime import datetime
from decimal import Decimal

import pandas as pd
from sqlalchemy import text

import retention_analysis as ra
from db_utils import get_engine

CUTOFF = datetime(2018, 8, 21, 23, 59, 59)   # same cutoff as Module 5

CTE_BODY = """
m6_items AS (
  SELECT oi.order_id, SUM(oi.price) AS price, SUM(oi.freight_value) AS freight
  FROM order_items oi JOIN orders o ON o.order_id = oi.order_id
  WHERE o.is_revenue_order
  GROUP BY oi.order_id),
m6_pay AS (
  SELECT order_id, COUNT(*) AS n_payments, SUM(payment_value) AS paid,
         MAX(payment_type = 'credit_card' AND payment_value > 0) AS has_cc,
         MAX(payment_type = 'boleto'      AND payment_value > 0) AS has_boleto,
         MAX(payment_type = 'debit_card'  AND payment_value > 0) AS has_debit,
         MAX(payment_type = 'voucher'     AND payment_value > 0) AS has_voucher,
         MAX(CASE WHEN payment_type = 'credit_card' THEN payment_installments END) AS cc_inst
  FROM order_payments
  GROUP BY order_id),
m6_base AS (
  SELECT i.order_id, i.price, i.freight, p.n_payments, p.paid, p.cc_inst, p.has_voucher,
         CASE WHEN p.has_cc + p.has_boleto + p.has_debit + p.has_voucher = 0 THEN 'zero-value only'
              WHEN p.has_cc + p.has_boleto + p.has_debit + p.has_voucher > 1 THEN
                   CASE WHEN p.has_cc AND p.has_voucher AND p.has_boleto + p.has_debit = 0
                        THEN 'credit card + voucher' ELSE 'other mix' END
              WHEN p.has_cc     THEN 'credit card only'
              WHEN p.has_boleto THEN 'boleto only'
              WHEN p.has_debit  THEN 'debit card only'
              ELSE 'voucher only' END AS pattern
  FROM m6_items i JOIN m6_pay p ON p.order_id = i.order_id),
m6_rev AS (
  SELECT order_id, AVG(review_score) AS score FROM order_reviews GROUP BY order_id)
"""


def q(body: str) -> str:
    return "WITH " + CTE_BODY + body


A0 = """
SELECT COUNT(*) AS orders,
       SUM(ABS(paid - (price + freight)) <= 0.01) AS matched,
       SUM(paid - (price + freight) > 0.01) AS paid_more,
       SUM((price + freight) - paid > 0.01) AS paid_less,
       ROUND(SUM(price), 2) AS total_price,
       ROUND(SUM(freight), 2) AS total_freight,
       ROUND(SUM(paid), 2) AS total_paid,
       ROUND(SUM(paid) - SUM(price + freight), 2) AS total_difference,
       (SELECT COUNT(*) FROM order_payments op JOIN m6_base b2 ON b2.order_id = op.order_id) AS payment_rows
FROM m6_base"""

A1 = """
SELECT op.payment_type,
       COUNT(*) AS payment_rows,
       COUNT(DISTINCT op.order_id) AS orders_using,
       ROUND(100 * COUNT(DISTINCT op.order_id) / (SELECT COUNT(*) FROM m6_base), 2) AS pct_orders_using,
       ROUND(SUM(op.payment_value), 2) AS payment_value,
       ROUND(100 * SUM(op.payment_value) / (SELECT SUM(paid) FROM m6_base), 2) AS pct_value
FROM order_payments op JOIN m6_base b ON b.order_id = op.order_id
GROUP BY op.payment_type
ORDER BY payment_value DESC"""

A2 = """
SELECT pattern,
       COUNT(*) AS orders,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_orders,
       ROUND(SUM(paid), 2) AS paid,
       ROUND(100 * SUM(paid) / SUM(SUM(paid)) OVER (), 2) AS pct_paid,
       ROUND(AVG(paid), 2) AS avg_paid,
       ROUND(AVG(price), 2) AS avg_price
FROM m6_base
GROUP BY pattern
ORDER BY orders DESC"""

A3 = """
SELECT CASE WHEN cc_inst = 1 THEN '01' WHEN cc_inst <= 3 THEN '02-03' WHEN cc_inst <= 6 THEN '04-06'
            WHEN cc_inst <= 9 THEN '07-09' WHEN cc_inst = 10 THEN '10' ELSE '11+' END AS instalments,
       COUNT(*) AS orders,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_orders,
       ROUND(SUM(paid), 2) AS paid,
       ROUND(100 * SUM(paid) / SUM(SUM(paid)) OVER (), 2) AS pct_paid,
       ROUND(AVG(paid), 2) AS avg_paid
FROM m6_base
WHERE pattern = 'credit card only'
GROUP BY instalments
ORDER BY instalments"""

A3B = """
SELECT CASE WHEN paid < 50 THEN '1 <50' WHEN paid < 100 THEN '2 50-100' WHEN paid < 200 THEN '3 100-200'
            WHEN paid < 500 THEN '4 200-500' ELSE '5 500+' END AS value_band,
       COUNT(*) AS orders,
       ROUND(AVG(cc_inst), 2) AS avg_instalments,
       ROUND(100 * AVG(cc_inst > 1), 2) AS pct_2plus,
       ROUND(100 * AVG(cc_inst >= 10), 2) AS pct_10plus
FROM m6_base
WHERE pattern = 'credit card only'
GROUP BY value_band
ORDER BY value_band"""

A4 = """
SELECT CASE WHEN n_payments = 1 THEN '1' WHEN n_payments = 2 THEN '2'
            WHEN n_payments <= 5 THEN '3-5' ELSE '6+' END AS payments_per_order,
       COUNT(*) AS orders,
       ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_orders,
       SUM(has_voucher) AS orders_with_voucher,
       ROUND(AVG(paid), 2) AS avg_paid
FROM m6_base
GROUP BY payments_per_order
ORDER BY MIN(n_payments)"""

A5 = """
SELECT cc_inst AS instalments,
       COUNT(*) AS orders,
       SUM(paid - (price + freight) > 0.01) AS paid_more,
       ROUND(100 * AVG(paid - (price + freight) > 0.01), 2) AS pct_paid_more,
       ROUND(SUM(CASE WHEN paid - (price + freight) > 0.01 THEN paid - (price + freight) ELSE 0 END), 2)
           AS overpaid_total
FROM m6_base
WHERE pattern = 'credit card only' AND n_payments = 1
GROUP BY cc_inst
ORDER BY cc_inst"""

A6 = """
SELECT b.pattern,
       COUNT(*) AS orders,
       COUNT(r.order_id) AS reviewed,
       ROUND(AVG(r.score), 3) AS avg_score,
       SUM(r.score <= 2) AS low_1_2,
       ROUND(100 * SUM(r.score <= 2) / NULLIF(COUNT(r.order_id), 0), 2) AS pct_low
FROM m6_base b LEFT JOIN m6_rev r ON r.order_id = b.order_id
GROUP BY b.pattern
ORDER BY orders DESC"""

A7 = """
SELECT COALESCE(b.pattern, 'excluded (no items or no payment)') AS first_order_pattern,
       COUNT(*) AS customers,
       SUM(CASE WHEN c.first_ts + INTERVAL 90 DAY <= :data_end THEN 1 ELSE 0 END) AS eligible_90,
       SUM(CASE WHEN c.first_ts + INTERVAL 90 DAY <= :data_end
           AND c.next_genuine_ts <= c.first_ts + INTERVAL 90 DAY THEN 1 ELSE 0 END) AS returned_90,
       SUM(CASE WHEN c.first_ts + INTERVAL 180 DAY <= :data_end THEN 1 ELSE 0 END) AS eligible_180,
       SUM(CASE WHEN c.first_ts + INTERVAL 180 DAY <= :data_end
           AND c.next_genuine_ts <= c.first_ts + INTERVAL 180 DAY THEN 1 ELSE 0 END) AS returned_180
FROM cust c LEFT JOIN m6_base b ON b.order_id = c.first_order_id
GROUP BY first_order_pattern
ORDER BY customers DESC"""

M1 = """
WITH noitem AS (
  SELECT o.order_id, o.order_status, o.order_purchase_timestamp AS ts, c.customer_unique_id
  FROM orders o JOIN customers c ON c.customer_id = o.customer_id
  WHERE o.is_revenue_order
    AND NOT EXISTS (SELECT 1 FROM order_items oi WHERE oi.order_id = o.order_id)),
cust_orders AS (
  SELECT c.customer_unique_id, COUNT(*) AS revenue_orders, MIN(o.order_purchase_timestamp) AS first_ts
  FROM orders o JOIN customers c ON c.customer_id = o.customer_id
  WHERE o.is_revenue_order AND c.customer_unique_id IN (SELECT customer_unique_id FROM noitem)
  GROUP BY c.customer_unique_id)
SELECT n.order_id, n.order_status, n.ts,
       co.revenue_orders AS customer_revenue_orders,
       (n.ts = co.first_ts) AS is_first_order
FROM noitem n JOIN cust_orders co ON co.customer_unique_id = n.customer_unique_id
ORDER BY n.ts"""

QUERIES = [
    ("A0", "Scope and reconciliation (revenue orders with items and payments)", q(A0)),
    ("A1", "Payment mix by payment type", q(A1)),
    ("A2", "Order payment patterns", q(A2)),
    ("A3", "Credit-card-only orders by instalments", q(A3)),
    ("A3b", "Credit-card-only orders: instalments by order value", q(A3B)),
    ("A4", "Payments per order (split payments)", q(A4)),
    ("A5", "Overpayment by instalments (credit card only, single payment)", q(A5)),
    ("A6", "Payment pattern vs review score (association only)", q(A6)),
    ("A7", "First-order payment pattern vs genuine repeat purchase (association only)",
     ra.BASE + ",\n" + CTE_BODY + A7),
    ("M1", "Module 5 impact: the 8 revenue orders without items", M1),
]


def run_checks(r: dict[str, pd.DataFrame]) -> int:
    a0 = r["A0"].iloc[0]
    paid = a0["total_paid"]
    a2 = r["A2"]
    cc_only = int(a2.loc[a2["pattern"] == "credit card only", "orders"].sum())
    a7 = r["A7"]
    checks = [
        ("orders in scope = 98,198", int(a0["orders"]) == 98198),
        ("payment rows in scope = 102,565 (102,573 - 8 no-item orders)", int(a0["payment_rows"]) == 102565),
        ("matched / paid more / paid less = 97,897 / 262 / 39",
         (int(a0["matched"]), int(a0["paid_more"]), int(a0["paid_less"])) == (97897, 262, 39)),
        ("price in scope = 13,494,265.77", a0["total_price"] == Decimal("13494265.77")),
        ("price + 134.97 (no-payment order) = Module 5 revenue 13,494,400.74",
         a0["total_price"] + Decimal("134.97") == Decimal("13494400.74")),
        ("paid in scope = 15,738,221.95 (F5 total minus 915.06)", paid == Decimal("15738221.95")),
        ("A1 payment rows add up to scope", int(r["A1"]["payment_rows"].sum()) == int(a0["payment_rows"])),
        ("A1 payment value adds up to scope", sum(r["A1"]["payment_value"]) == paid),
        ("A2 orders add up to 98,198", int(a2["orders"].sum()) == 98198),
        ("A2 paid adds up to scope", sum(a2["paid"]) == paid),
        ("A3 orders = credit-card-only orders", int(r["A3"]["orders"].sum()) == cc_only),
        ("A3b orders = credit-card-only orders", int(r["A3b"]["orders"].sum()) == cc_only),
        ("A4 orders add up to 98,198", int(r["A4"]["orders"].sum()) == 98198),
        ("A5 orders <= credit-card-only orders", int(r["A5"]["orders"].sum()) <= cc_only),
        ("A6 orders add up to 98,198 (review join adds no rows)", int(r["A6"]["orders"].sum()) == 98198),
        ("A7 customers = 94,990", int(a7["customers"].sum()) == 94990),
        ("A7 90-day eligible / returned = 75,912 / 973 (Module 5)",
         (int(a7["eligible_90"].sum()), int(a7["returned_90"].sum())) == (75912, 973)),
        ("A7 180-day eligible / returned = 55,138 / 1,081 (Module 5)",
         (int(a7["eligible_180"].sum()), int(a7["returned_180"].sum())) == (55138, 1081)),
        ("M1 lists the 8 no-item revenue orders", len(r["M1"]) == 8),
    ]
    print("\n=== CHECKS")
    failed = 0
    for name, ok in checks:
        failed += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print(f"\n{len(checks) - failed} of {len(checks)} checks passed.")
    return failed


def main() -> None:
    if len(sys.argv) > 1:
        sys.exit("Run without arguments.")
    pd.set_option("display.width", 300)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_rows", 200)
    engine = get_engine()
    results: dict[str, pd.DataFrame] = {}
    with engine.connect() as conn:
        version, db = conn.execute(text("SELECT VERSION(), DATABASE()")).one()
        print(f"Connected: MySQL {version} | database={db} | run at {datetime.now():%Y-%m-%d %H:%M:%S}")
        print(f"Repeat-purchase cutoff (A7): {CUTOFF}")
        conn.execute(text("SET SESSION max_execution_time = 60000"))
        for key, title, sql in QUERIES:
            print(f"\n=== {key}. {title}", flush=True)
            t0 = time.perf_counter()
            params = {"data_end": CUTOFF} if ":data_end" in sql else None
            df = pd.read_sql(text(sql), conn, params=params, coerce_float=False)
            if key == "A6":
                df["ci95_pct_low"] = [ra.wilson(int(k), int(n)) if n else "n/a"
                                      for k, n in zip(df["low_1_2"].fillna(0), df["reviewed"])]
            if key == "A7":
                df = ra.add_rates(ra.to_int(df))
            results[key] = df
            print(df.to_string(index=False))
            print(f"({time.perf_counter() - t0:.1f} s)", flush=True)
        conn.rollback()
    failed = run_checks(results)
    print(f"\nOVERALL: {'ALL CHECKS PASSED' if failed == 0 else f'{failed} CHECK(S) FAILED'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()