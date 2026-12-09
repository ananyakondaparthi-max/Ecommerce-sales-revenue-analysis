-- Module 3 KPI queries for olist_ecommerce. Read-only.
-- Revenue = item prices without freight, revenue orders only (is_revenue_order).
USE olist_ecommerce;

-- A. Row counts per table
SELECT 'category_translation' AS tbl, COUNT(*) AS n FROM category_translation
UNION ALL SELECT 'geolocation',    COUNT(*) FROM geolocation
UNION ALL SELECT 'customers',      COUNT(*) FROM customers
UNION ALL SELECT 'sellers',        COUNT(*) FROM sellers
UNION ALL SELECT 'products',       COUNT(*) FROM products
UNION ALL SELECT 'orders',         COUNT(*) FROM orders
UNION ALL SELECT 'order_items',    COUNT(*) FROM order_items
UNION ALL SELECT 'order_payments', COUNT(*) FROM order_payments
UNION ALL SELECT 'order_reviews',  COUNT(*) FROM order_reviews;

-- B. Order totals agree with item rows (expected: both 13494400.74)
SELECT
  (SELECT COUNT(*)         FROM orders WHERE is_revenue_order) AS revenue_orders,
  (SELECT SUM(items_total) FROM orders WHERE is_revenue_order) AS sum_items_total,
  (SELECT SUM(oi.price)    FROM order_items oi JOIN orders o USING (order_id)
                           WHERE o.is_revenue_order)           AS sum_item_prices;

-- C. Monthly revenue in the trend window
SELECT purchase_month,
       COUNT(*)                              AS orders,
       SUM(items_total)                      AS item_revenue,
       SUM(freight_total)                    AS freight,
       ROUND(SUM(items_total) / COUNT(*), 2) AS avg_order_value
FROM orders
WHERE is_revenue_order AND in_trend_window
GROUP BY purchase_month
ORDER BY purchase_month;

-- D. Top 10 categories by item revenue
SELECT p.product_category_name_english AS category,
       COUNT(DISTINCT oi.order_id)     AS orders,
       SUM(oi.price)                   AS item_revenue
FROM order_items oi
JOIN orders   o USING (order_id)
JOIN products p USING (product_id)
WHERE o.is_revenue_order
GROUP BY p.product_category_name_english
ORDER BY item_revenue DESC
LIMIT 10;