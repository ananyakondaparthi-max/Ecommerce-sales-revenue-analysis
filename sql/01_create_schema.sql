-- Module 3 schema for olist_ecommerce.
-- Creates empty tables only. Never drops, alters or loads anything.
-- Plain CREATE TABLE on purpose: if a table already exists, the script stops with an error.
USE olist_ecommerce;

CREATE TABLE category_translation (
    product_category_name          VARCHAR(60) NOT NULL,
    product_category_name_english  VARCHAR(60) NOT NULL,
    is_manual_translation          BOOLEAN     NOT NULL,
    PRIMARY KEY (product_category_name),
    UNIQUE KEY uq_translation_english (product_category_name_english)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE geolocation (
    geolocation_zip_code_prefix  CHAR(5)      NOT NULL,
    geolocation_lat              DOUBLE       NOT NULL,
    geolocation_lng              DOUBLE       NOT NULL,
    n_points                     INT UNSIGNED NOT NULL,
    geolocation_city             VARCHAR(50)  NOT NULL,
    geolocation_state            CHAR(2)      NOT NULL,
    PRIMARY KEY (geolocation_zip_code_prefix),
    CONSTRAINT chk_geo_zip CHECK (geolocation_zip_code_prefix REGEXP '^[0-9]{5}$')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- No FK to geolocation: 278 customer zips have no match (see flag_geo_missing).
CREATE TABLE customers (
    customer_id               CHAR(32)    NOT NULL,
    customer_unique_id        CHAR(32)    NOT NULL,
    customer_zip_code_prefix  CHAR(5)     NOT NULL,
    customer_city             VARCHAR(50) NOT NULL,
    customer_state            CHAR(2)     NOT NULL,
    customer_lat              DOUBLE      NULL,
    customer_lng              DOUBLE      NULL,
    flag_geo_missing          BOOLEAN     NOT NULL,
    PRIMARY KEY (customer_id),
    KEY idx_customers_unique_id (customer_unique_id),
    CONSTRAINT chk_customers_zip CHECK (customer_zip_code_prefix REGEXP '^[0-9]{5}$')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- No FK to geolocation: 7 seller zips have no match.
CREATE TABLE sellers (
    seller_id               CHAR(32)    NOT NULL,
    seller_zip_code_prefix  CHAR(5)     NOT NULL,
    seller_city             VARCHAR(50) NOT NULL,
    seller_state            CHAR(2)     NOT NULL,
    seller_lat              DOUBLE      NULL,
    seller_lng              DOUBLE      NULL,
    flag_geo_missing        BOOLEAN     NOT NULL,
    PRIMARY KEY (seller_id),
    CONSTRAINT chk_sellers_zip CHECK (seller_zip_code_prefix REGEXP '^[0-9]{5}$')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE products (
    product_id                     CHAR(32)          NOT NULL,
    product_category_name          VARCHAR(60)       NOT NULL,
    product_name_length            SMALLINT UNSIGNED NULL,
    product_description_length     SMALLINT UNSIGNED NULL,
    product_photos_qty             TINYINT UNSIGNED  NULL,
    product_weight_g               INT UNSIGNED      NULL,
    product_length_cm              SMALLINT UNSIGNED NULL,
    product_height_cm              SMALLINT UNSIGNED NULL,
    product_width_cm               SMALLINT UNSIGNED NULL,
    flag_category_missing          BOOLEAN           NOT NULL,
    product_weight_g_original      INT UNSIGNED      NULL,
    flag_weight_zero               BOOLEAN           NOT NULL,
    product_category_name_english  VARCHAR(60)       NOT NULL,
    PRIMARY KEY (product_id),
    CONSTRAINT fk_products_category FOREIGN KEY (product_category_name)
        REFERENCES category_translation (product_category_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE orders (
    order_id                         CHAR(32)          NOT NULL,
    customer_id                      CHAR(32)          NOT NULL,
    order_status                     VARCHAR(20)       NOT NULL,
    order_purchase_timestamp         DATETIME          NOT NULL,
    order_approved_at                DATETIME          NULL,
    order_delivered_carrier_date     DATETIME          NULL,
    order_delivered_customer_date    DATETIME          NULL,
    order_estimated_delivery_date    DATETIME          NOT NULL,
    purchase_month                   CHAR(7)           NOT NULL,
    in_trend_window                  BOOLEAN           NOT NULL,
    is_revenue_order                 BOOLEAN           NOT NULL,
    flag_carrier_before_purchase     BOOLEAN           NOT NULL,
    flag_delivered_before_carrier    BOOLEAN           NOT NULL,
    flag_canceled_with_delivery      BOOLEAN           NOT NULL,
    flag_delivered_missing_approval  BOOLEAN           NOT NULL,
    flag_delivered_missing_carrier   BOOLEAN           NOT NULL,
    flag_delivered_missing_delivery  BOOLEAN           NOT NULL,
    exclude_from_delivery_stage      BOOLEAN           NOT NULL,
    n_items                          SMALLINT UNSIGNED NOT NULL,
    items_total                      DECIMAL(10,2)     NULL,
    freight_total                    DECIMAL(10,2)     NULL,
    n_payments                       SMALLINT UNSIGNED NOT NULL,
    payment_total                    DECIMAL(10,2)     NULL,
    has_items                        BOOLEAN           NOT NULL,
    has_payment                      BOOLEAN           NOT NULL,
    payment_diff                     DECIMAL(10,2)     NULL,   -- signed: 209 negatives
    payment_mismatch                 VARCHAR(5)        NULL,
    PRIMARY KEY (order_id),
    UNIQUE KEY uq_orders_customer (customer_id),
    KEY idx_orders_purchase_ts (order_purchase_timestamp),
    CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) REFERENCES customers (customer_id),
    CONSTRAINT chk_orders_status CHECK (order_status IN
        ('delivered','shipped','canceled','unavailable','invoiced','processing','created','approved')),
    CONSTRAINT chk_orders_month CHECK (purchase_month REGEXP '^[0-9]{4}-[0-9]{2}$'),
    CONSTRAINT chk_orders_items_total   CHECK (items_total   >= 0),
    CONSTRAINT chk_orders_freight_total CHECK (freight_total >= 0),
    CONSTRAINT chk_orders_payment_total CHECK (payment_total >= 0),
    CONSTRAINT chk_orders_mismatch_vals CHECK (payment_mismatch IN ('none','over','under')),
    CONSTRAINT chk_orders_mismatch_null CHECK ((payment_mismatch IS NULL) = (payment_diff IS NULL))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE order_items (
    order_id                      CHAR(32)          NOT NULL,
    order_item_id                 SMALLINT UNSIGNED NOT NULL,
    product_id                    CHAR(32)          NOT NULL,
    seller_id                     CHAR(32)          NOT NULL,
    shipping_limit_date           DATETIME          NULL,
    price                         DECIMAL(10,2)     NOT NULL,
    freight_value                 DECIMAL(10,2)     NOT NULL,
    shipping_limit_date_original  DATETIME          NOT NULL,
    flag_shipping_limit_invalid   BOOLEAN           NOT NULL,
    PRIMARY KEY (order_id, order_item_id),
    CONSTRAINT fk_items_order   FOREIGN KEY (order_id)   REFERENCES orders (order_id),
    CONSTRAINT fk_items_product FOREIGN KEY (product_id) REFERENCES products (product_id),
    CONSTRAINT fk_items_seller  FOREIGN KEY (seller_id)  REFERENCES sellers (seller_id),
    CONSTRAINT chk_items_price   CHECK (price >= 0),
    CONSTRAINT chk_items_freight CHECK (freight_value >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE order_payments (
    order_id                       CHAR(32)          NOT NULL,
    payment_sequential             SMALLINT UNSIGNED NOT NULL,
    payment_type                   VARCHAR(20)       NOT NULL,
    payment_installments           TINYINT UNSIGNED  NOT NULL,
    payment_value                  DECIMAL(10,2)     NOT NULL,
    flag_zero_value                BOOLEAN           NOT NULL,
    payment_installments_original  TINYINT UNSIGNED  NOT NULL,
    flag_installments_corrected    BOOLEAN           NOT NULL,
    PRIMARY KEY (order_id, payment_sequential),
    CONSTRAINT fk_payments_order FOREIGN KEY (order_id) REFERENCES orders (order_id),
    CONSTRAINT chk_payments_type CHECK (payment_type IN
        ('credit_card','boleto','voucher','debit_card','not_defined')),
    CONSTRAINT chk_payments_value CHECK (payment_value >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE order_reviews (
    review_id                    CHAR(32)         NOT NULL,
    order_id                     CHAR(32)         NOT NULL,
    review_score                 TINYINT UNSIGNED NOT NULL,
    review_comment_title         VARCHAR(100)     NULL,
    review_comment_message       VARCHAR(500)     NULL,
    review_creation_date         DATETIME         NOT NULL,
    review_answer_timestamp      DATETIME         NOT NULL,
    is_latest_review             BOOLEAN          NOT NULL,
    flag_review_id_shared        BOOLEAN          NOT NULL,
    flag_order_multiple_reviews  BOOLEAN          NOT NULL,
    -- Filled in by MySQL, never by the loader. UNIQUE allows many NULLs,
    -- so this enforces "at most one latest review per order".
    latest_order_id CHAR(32) GENERATED ALWAYS AS (IF(is_latest_review, order_id, NULL)) STORED,
    PRIMARY KEY (review_id, order_id),
    UNIQUE KEY uq_reviews_one_latest (latest_order_id),
    KEY idx_reviews_order (order_id),
    CONSTRAINT fk_reviews_order FOREIGN KEY (order_id) REFERENCES orders (order_id),
    CONSTRAINT chk_reviews_score CHECK (review_score BETWEEN 1 AND 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;