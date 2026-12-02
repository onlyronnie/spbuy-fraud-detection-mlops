-- PBI-09-T03: schema tests. Run AFTER sql/schema.sql.
-- Everything runs inside one transaction and is rolled back at the end,
-- so no test rows stay in the database.
-- Each test prints PASS or FAIL. INSERT IGNORE turns a rejected row into a
-- warning instead of stopping the script; each test then counts the rows to
-- prove the bad row was not stored. (ROW_COUNT() is not used because MySQL
-- Workbench runs its own statements in between and resets it.)

USE spbuy;
START TRANSACTION;

-- Setup: one batch, one customer, one order with its label.
INSERT INTO batch_runs (batch_id, source, status) VALUES ('schema_test_1', 'tests/test_schema.sql', 'loaded');
INSERT INTO customers (country_code, customer_id, first_batch_id) VALUES ('MY', 'tc1', 'schema_test_1');
INSERT INTO customer_snapshots (country_code, customer_id, batch_id, num_orders_last_50days)
VALUES ('MY', 'tc1', 'schema_test_1', 5);
INSERT INTO orders (country_code, order_id, batch_id, order_value) VALUES ('MY', 'to1', 'schema_test_1', 10);
INSERT INTO orders (country_code, order_id, batch_id, order_value) VALUES ('PH', 'to1', 'schema_test_1', 99);
INSERT INTO labels (country_code, order_id, customer_id, is_fraud, batch_id, snapshot_batch_id)
VALUES ('MY', 'to1', 'tc1', 1, 'schema_test_1', 'schema_test_1');

-- T1 duplicate order key is rejected
INSERT IGNORE INTO orders (country_code, order_id, batch_id, order_value) VALUES ('MY', 'to1', 'schema_test_1', 555);
SELECT 'T1 duplicate order key rejected' AS test,
       IF((SELECT COUNT(*) FROM orders WHERE country_code = 'MY' AND order_id = 'to1') = 1
          AND (SELECT order_value FROM orders WHERE country_code = 'MY' AND order_id = 'to1') = 10,
          'PASS', 'FAIL') AS result;

-- T2 duplicate label key is rejected
INSERT IGNORE INTO labels (country_code, order_id, customer_id, is_fraud, batch_id)
VALUES ('MY', 'to1', 'tc1', 0, 'schema_test_1');
SELECT 'T2 duplicate label key rejected' AS test,
       IF((SELECT COUNT(*) FROM labels WHERE country_code = 'MY' AND order_id = 'to1') = 1
          AND (SELECT is_fraud FROM labels WHERE country_code = 'MY' AND order_id = 'to1') = 1,
          'PASS', 'FAIL') AS result;

-- T3 duplicate customer key is rejected
INSERT IGNORE INTO customers (country_code, customer_id, first_batch_id) VALUES ('MY', 'tc1', 'schema_test_1');
SELECT 'T3 duplicate customer key rejected' AS test,
       IF((SELECT COUNT(*) FROM customers WHERE country_code = 'MY' AND customer_id = 'tc1') = 1,
          'PASS', 'FAIL') AS result;

-- T4 is_fraud must be 0 or 1
INSERT IGNORE INTO labels (country_code, order_id, customer_id, is_fraud, batch_id)
VALUES ('MY', 'to2', 'tc1', 2, 'schema_test_1');
SELECT 'T4 is_fraud = 2 rejected' AS test,
       IF((SELECT COUNT(*) FROM labels WHERE order_id = 'to2') = 0, 'PASS', 'FAIL') AS result;

-- T5 a label cannot point to a customer snapshot that does not exist
INSERT IGNORE INTO labels (country_code, order_id, customer_id, is_fraud, batch_id, snapshot_batch_id)
VALUES ('MY', 'to3', 'tc1', 0, 'schema_test_1', 'no_such_batch');
SELECT 'T5 missing snapshot reference rejected' AS test,
       IF((SELECT COUNT(*) FROM labels WHERE order_id = 'to3') = 0, 'PASS', 'FAIL') AS result;

-- T6 a row cannot point to a batch that does not exist
INSERT IGNORE INTO orders (country_code, order_id, batch_id) VALUES ('MY', 'to4', 'no_such_batch');
SELECT 'T6 missing batch reference rejected' AS test,
       IF((SELECT COUNT(*) FROM orders WHERE order_id = 'to4') = 0, 'PASS', 'FAIL') AS result;

-- T7 the same order_id in another country is a different order
SELECT 'T7 same order_id in two countries stays separate' AS test,
       IF((SELECT COUNT(*) FROM orders WHERE order_id = 'to1') = 2, 'PASS', 'FAIL') AS result;

-- T8 view gives exactly one row per labelled order, with the right country
SELECT 'T8 view has one row per labelled order' AS test,
       IF((SELECT COUNT(*) FROM labelled_orders WHERE order_id = 'to1') = 1
          AND (SELECT country_code FROM labelled_orders WHERE order_id = 'to1') = 'MY',
          'PASS', 'FAIL') AS result;

-- T9 a later customer update adds a new snapshot and leaves the old order unchanged
INSERT INTO batch_runs (batch_id, source, status) VALUES ('schema_test_2', 'tests/test_schema.sql', 'loaded');
INSERT INTO customer_snapshots (country_code, customer_id, batch_id, num_orders_last_50days)
VALUES ('MY', 'tc1', 'schema_test_2', 9);
SELECT 'T9 older order keeps its original customer snapshot' AS test,
       IF((SELECT num_orders_last_50days FROM labelled_orders WHERE order_id = 'to1') = 5
          AND (SELECT COUNT(*) FROM customer_snapshots WHERE customer_id = 'tc1') = 2,
          'PASS', 'FAIL') AS result;

-- T10 an orphan label (no order) can be stored but is not in the view
INSERT INTO labels (country_code, order_id, customer_id, is_fraud, batch_id, snapshot_batch_id)
VALUES ('MY', 'orphan1', 'tc1', 0, 'schema_test_1', 'schema_test_1');
SELECT 'T10 orphan label stored but excluded from view' AS test,
       IF((SELECT COUNT(*) FROM labels WHERE order_id = 'orphan1') = 1
          AND (SELECT COUNT(*) FROM labelled_orders WHERE order_id = 'orphan1') = 0,
          'PASS', 'FAIL') AS result;

-- Remove every test row.
ROLLBACK;

SELECT 'Cleanup: no test rows left' AS test,
       IF((SELECT COUNT(*) FROM batch_runs WHERE batch_id LIKE 'schema_test%') = 0, 'PASS', 'FAIL') AS result;
