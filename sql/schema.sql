-- PBI-09: SP-buy RDS schema (MySQL 8.4)
-- Keys follow decision D-01: country_code + order_id, country_code + customer_id.
-- Safe to rerun: creates only what is missing, never drops data.

CREATE DATABASE IF NOT EXISTS spbuy;
USE spbuy;

-- One row per data load (base file or new batch).
CREATE TABLE IF NOT EXISTS batch_runs (
    batch_id        VARCHAR(64)  NOT NULL,
    source          VARCHAR(1024) NULL,
    status          ENUM('started', 'loaded', 'failed') NOT NULL DEFAULT 'started',
    started_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at     DATETIME     NULL,
    customers_rows  INT          NULL,
    orders_rows     INT          NULL,
    labels_rows     INT          NULL,
    message         TEXT         NULL,
    PRIMARY KEY (batch_id)
);

-- Who the customer is. One row per customer; never overwritten.
CREATE TABLE IF NOT EXISTS customers (
    country_code    VARCHAR(8)   NOT NULL,
    customer_id     VARCHAR(64)  NOT NULL,
    first_batch_id  VARCHAR(64)  NOT NULL,
    PRIMARY KEY (country_code, customer_id),
    CONSTRAINT fk_customers_batch FOREIGN KEY (first_batch_id) REFERENCES batch_runs (batch_id)
);

-- Customer values as they were in one batch. A new batch adds a row;
-- older rows are never updated, so old orders keep their original values.
CREATE TABLE IF NOT EXISTS customer_snapshots (
    country_code                      VARCHAR(8)    NOT NULL,
    customer_id                       VARCHAR(64)   NOT NULL,
    batch_id                          VARCHAR(64)   NOT NULL,
    mobile_verified                   BOOLEAN       NULL,
    num_orders_last_50days            DOUBLE        NULL,
    num_cancelled_orders_last_50days  DOUBLE        NULL,
    num_refund_orders_last_50days     DOUBLE        NULL,
    total_payment_last_50days         DOUBLE        NULL,
    num_associated_customers          DOUBLE        NULL,
    first_order_datetime              DATETIME      NULL,
    flag_mobile_unrecognised          BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_invalid_first_order_datetime BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_invalid_number               BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_negative_number              BOOLEAN       NOT NULL DEFAULT FALSE,
    PRIMARY KEY (country_code, customer_id, batch_id),
    CONSTRAINT fk_snapshots_customer FOREIGN KEY (country_code, customer_id)
        REFERENCES customers (country_code, customer_id),
    CONSTRAINT fk_snapshots_batch FOREIGN KEY (batch_id) REFERENCES batch_runs (batch_id)
);

-- Cleaned orders (business values, not scaled model features).
CREATE TABLE IF NOT EXISTS orders (
    country_code               VARCHAR(8)    NOT NULL,
    order_id                   VARCHAR(64)   NOT NULL,
    batch_id                   VARCHAR(64)   NOT NULL,
    collect_type               VARCHAR(32)   NULL,
    payment_method             VARCHAR(64)   NULL,
    order_value                DOUBLE        NULL,
    num_items_ordered          DOUBLE        NULL,
    refund_value               DOUBLE        NULL,
    order_date                 DATE          NULL,
    flag_collect_unknown       BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_invalid_order_date    BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_invalid_number        BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_negative_number       BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_refund_exceeds_order  BOOLEAN       NOT NULL DEFAULT FALSE,
    flag_order_before_customer BOOLEAN       NOT NULL DEFAULT FALSE,
    PRIMARY KEY (country_code, order_id),
    CONSTRAINT fk_orders_batch FOREIGN KEY (batch_id) REFERENCES batch_runs (batch_id)
);

-- Fraud labels. No foreign key to orders on purpose: orphan labels are kept
-- for audit, and the labelled_orders view only shows fully matched rows.
-- snapshot_batch_id = the customer snapshot this order uses (set by the loader).
CREATE TABLE IF NOT EXISTS labels (
    country_code       VARCHAR(8)   NOT NULL,
    order_id           VARCHAR(64)  NOT NULL,
    customer_id        VARCHAR(64)  NOT NULL,
    is_fraud           TINYINT      NOT NULL,
    batch_id           VARCHAR(64)  NOT NULL,
    snapshot_batch_id  VARCHAR(64)  NULL,
    PRIMARY KEY (country_code, order_id),
    KEY idx_labels_customer (country_code, customer_id),
    CONSTRAINT chk_labels_is_fraud CHECK (is_fraud IN (0, 1)),
    CONSTRAINT fk_labels_batch FOREIGN KEY (batch_id) REFERENCES batch_runs (batch_id),
    CONSTRAINT fk_labels_snapshot FOREIGN KEY (country_code, customer_id, snapshot_batch_id)
        REFERENCES customer_snapshots (country_code, customer_id, batch_id)
);

-- Training and analysis data: one row per fully matched labelled order.
-- For model training, select inputs with build_features() (PBI-06); refund_value,
-- the 50-day counters and mobile_verified are for analysis only (possible leakage).
CREATE OR REPLACE VIEW labelled_orders AS
SELECT o.country_code, o.order_id, l.customer_id, l.is_fraud,
       o.collect_type, o.payment_method, o.order_value, o.num_items_ordered,
       o.refund_value, o.order_date,
       s.mobile_verified, s.num_orders_last_50days, s.num_cancelled_orders_last_50days,
       s.num_refund_orders_last_50days, s.total_payment_last_50days,
       s.num_associated_customers, s.first_order_datetime,
       o.flag_collect_unknown, o.flag_invalid_order_date, o.flag_invalid_number,
       o.flag_negative_number, o.flag_refund_exceeds_order, o.flag_order_before_customer,
       s.flag_mobile_unrecognised, s.flag_invalid_first_order_datetime,
       s.flag_invalid_number  AS customer_flag_invalid_number,
       s.flag_negative_number AS customer_flag_negative_number,
       o.batch_id AS order_batch_id, l.snapshot_batch_id
FROM orders o
JOIN labels l
  ON l.country_code = o.country_code AND l.order_id = o.order_id
JOIN customer_snapshots s
  ON s.country_code = l.country_code AND s.customer_id = l.customer_id
 AND s.batch_id = l.snapshot_batch_id;
