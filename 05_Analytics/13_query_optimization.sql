-- index testing: EXPLAIN ANALYZE before and after adding indexes
-- we drop the fact table indexes, time 7 queries, add new indexes, then time them again
-- results go into project_reporting.query_perf_results so the indexing report can read them
-- safe to run again, it always starts from the same point
SET search_path = project_dw, project_reporting;

-- the 7 test queries, kept in a table so before and after run exactly the same SQL
DROP TABLE IF EXISTS project_reporting.perf_test_queries;
CREATE TABLE project_reporting.perf_test_queries (
    query_id     VARCHAR(5) PRIMARY KEY,
    description  TEXT NOT NULL,
    helped_by    TEXT NOT NULL,      -- the index we made for this query
    sql_text     TEXT NOT NULL
);

INSERT INTO project_reporting.perf_test_queries VALUES
('T1', 'Purchase history of one customer',
       'ix_fs_customer_date',
$q$SELECT d.full_date, f.order_id, p.product_name, f.quantity, f.net_revenue
FROM project_dw.fact_sales f
JOIN project_dw.dim_date d    ON d.date_key = f.date_key
JOIN project_dw.dim_product p ON p.product_key = f.product_key
WHERE f.customer_key = 42
ORDER BY d.full_date$q$),

('T2', 'Revenue by category for one month (June 2025)',
       'ix_fs_date_cover',
$q$SELECT p.category, SUM(f.net_revenue) AS revenue
FROM project_dw.fact_sales f
JOIN project_dw.dim_product p ON p.product_key = f.product_key
WHERE f.date_key BETWEEN 20250601 AND 20250630
GROUP BY p.category$q$),

('T3', 'Monthly trend of one product in 2025',
       'ix_fs_product_date (covering -> index-only scan)',
$q$SELECT f.date_key / 100 AS yyyymm, SUM(f.quantity) AS units, SUM(f.net_revenue) AS revenue
FROM project_dw.fact_sales f
WHERE f.product_key = 17
  AND f.date_key BETWEEN 20250101 AND 20251231
GROUP BY f.date_key / 100
ORDER BY 1$q$),

('T4', 'Yearly revenue for one city through one channel',
       'ix_fs_region_channel',
$q$SELECT d.year, SUM(f.net_revenue) AS revenue, COUNT(DISTINCT f.order_id) AS orders
FROM project_dw.fact_sales f
JOIN project_dw.dim_date d ON d.date_key = f.date_key
WHERE f.region_key = 5 AND f.channel_key = 2
GROUP BY d.year$q$),

('T5', 'Sales made under one promotion',
       'ix_fs_promo_partial (partial index, promoted lines only)',
$q$SELECT f.order_id, f.product_key, f.quantity, f.discount_amount, f.net_revenue
FROM project_dw.fact_sales f
WHERE f.promotion_key = 7$q$),

('T6', 'Stock history of one product in all cities',
       'ix_inv_product_date',
$q$SELECT i.date_key, i.region_key, i.quantity_on_hand, i.reorder_level
FROM project_dw.fact_inventory_snapshot i
WHERE i.product_key = 17
ORDER BY i.date_key$q$),

('T7', 'Control: revenue for every month (reads the whole table)',
       'none expected (a full scan is the right plan)',
$q$SELECT d.year, d.month_number, SUM(f.net_revenue) AS revenue
FROM project_dw.fact_sales f
JOIN project_dw.dim_date d ON d.date_key = f.date_key
GROUP BY d.year, d.month_number$q$);

-- results table, and a function that runs each query 10 times and keeps the median
DROP TABLE IF EXISTS project_reporting.query_perf_results;
CREATE TABLE project_reporting.query_perf_results (
    run_label      VARCHAR(10) NOT NULL,
    query_id       VARCHAR(5)  NOT NULL,
    total_cost     NUMERIC(12,2),                 -- planner's estimated cost
    median_ms      NUMERIC(10,3),
    min_ms         NUMERIC(10,3),
    runs           INT,
    scan_nodes     TEXT,
    indexes_used   TEXT,
    plan_text      TEXT,
    captured_at    TIMESTAMP DEFAULT now(),
    PRIMARY KEY (run_label, query_id)
);

CREATE OR REPLACE FUNCTION project_reporting.measure_queries(p_label TEXT, p_runs INT DEFAULT 10)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE
    q        RECORD;
    line     RECORD;
    plan     JSON;
    ptxt     TEXT;
    times    NUMERIC[];
    i        INT;
BEGIN
    DELETE FROM project_reporting.query_perf_results WHERE run_label = p_label;
    FOR q IN SELECT * FROM project_reporting.perf_test_queries ORDER BY query_id LOOP
        -- one warm-up run first so the data is already in memory
        EXECUTE 'EXPLAIN (ANALYZE, FORMAT JSON) ' || q.sql_text INTO plan;

        times := '{}';
        FOR i IN 1..p_runs LOOP
            EXECUTE 'EXPLAIN (ANALYZE, FORMAT JSON) ' || q.sql_text INTO plan;
            times := times || (plan->0->>'Execution Time')::NUMERIC;
        END LOOP;

        -- also keep the normal text plan for the report
        ptxt := '';
        FOR line IN EXECUTE 'EXPLAIN (ANALYZE, COSTS, BUFFERS) ' || q.sql_text LOOP
            ptxt := ptxt || line."QUERY PLAN" || E'\n';
        END LOOP;

        INSERT INTO project_reporting.query_perf_results
               (run_label, query_id, total_cost, median_ms, min_ms, runs, scan_nodes, indexes_used, plan_text)
        SELECT p_label, q.query_id,
               (plan->0->'Plan'->>'Total Cost')::NUMERIC,
               (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY t) FROM unnest(times) t)::NUMERIC,
               (SELECT MIN(t) FROM unnest(times) t),
               p_runs,
               (SELECT string_agg(DISTINCT m[1], ', ')
                  FROM regexp_matches(plan::TEXT, '"Node Type": "([^"]*Scan)"', 'g') m),
               (SELECT string_agg(DISTINCT m[1], ', ')
                  FROM regexp_matches(plan::TEXT, '"Index Name": "([^"]+)"', 'g') m),
               ptxt;
    END LOOP;
END $$;

-- step 1: drop the fact table indexes so we start with none
-- primary keys and unique constraints stay, they protect the data
DROP INDEX IF EXISTS project_dw.ix_fact_sales_date;
DROP INDEX IF EXISTS project_dw.ix_fact_sales_customer;
DROP INDEX IF EXISTS project_dw.ix_fact_sales_product;
DROP INDEX IF EXISTS project_dw.ix_fact_sales_region;
DROP INDEX IF EXISTS project_dw.ix_fs_customer_date;
DROP INDEX IF EXISTS project_dw.ix_fs_date_cover;
DROP INDEX IF EXISTS project_dw.ix_fs_product_date;
DROP INDEX IF EXISTS project_dw.ix_fs_region_channel;
DROP INDEX IF EXISTS project_dw.ix_fs_promo_partial;
DROP INDEX IF EXISTS project_dw.ix_inv_product_date;

ANALYZE project_dw.fact_sales;
ANALYZE project_dw.fact_inventory_snapshot;

-- step 2: before, no indexes
-- one plan printed in full here, the rest are saved by measure_queries
EXPLAIN ANALYZE
SELECT d.full_date, f.order_id, p.product_name, f.quantity, f.net_revenue
FROM project_dw.fact_sales f
JOIN project_dw.dim_date d    ON d.date_key = f.date_key
JOIN project_dw.dim_product p ON p.product_key = f.product_key
WHERE f.customer_key = 42
ORDER BY d.full_date;

SELECT project_reporting.measure_queries('before');

-- step 3: create the indexes
-- T1: customer first, then date, so a customer's history comes back already sorted
CREATE INDEX ix_fs_customer_date  ON project_dw.fact_sales (customer_key, date_key);

-- T2: covering index for date ranges, it carries the columns the query needs
CREATE INDEX ix_fs_date_cover     ON project_dw.fact_sales (date_key)
                                     INCLUDE (product_key, quantity, net_revenue);

-- T3: product + date with the measures included, so the table itself is never read
CREATE INDEX ix_fs_product_date   ON project_dw.fact_sales (product_key, date_key)
                                     INCLUDE (quantity, net_revenue);

-- T4: region and channel together
CREATE INDEX ix_fs_region_channel ON project_dw.fact_sales (region_key, channel_key);

-- T5: partial index on promoted lines only, most lines have no promotion so it stays tiny
CREATE INDEX ix_fs_promo_partial  ON project_dw.fact_sales (promotion_key)
                                     WHERE promotion_key <> 0;

-- T6: the existing unique index starts with date_key, which doesn't help a product lookup
CREATE INDEX ix_inv_product_date  ON project_dw.fact_inventory_snapshot (product_key, date_key);

-- refresh the planner's statistics
ANALYZE project_dw.fact_sales;
ANALYZE project_dw.fact_inventory_snapshot;

-- step 4: after, same queries with the indexes in place
EXPLAIN ANALYZE
SELECT d.full_date, f.order_id, p.product_name, f.quantity, f.net_revenue
FROM project_dw.fact_sales f
JOIN project_dw.dim_date d    ON d.date_key = f.date_key
JOIN project_dw.dim_product p ON p.product_key = f.product_key
WHERE f.customer_key = 42
ORDER BY d.full_date;

SELECT project_reporting.measure_queries('after');

-- step 5: compare time and cost side by side
SELECT t.query_id,
       t.description,
       b.scan_nodes                                    AS plan_before,
       a.scan_nodes                                    AS plan_after,
       b.total_cost                                    AS cost_before,
       a.total_cost                                    AS cost_after,
       ROUND(100.0 * (b.total_cost - a.total_cost) / NULLIF(b.total_cost, 0), 1) AS cost_saved_pct,
       b.median_ms                                     AS ms_before,
       a.median_ms                                     AS ms_after,
       ROUND(b.median_ms / NULLIF(a.median_ms, 0), 1)  AS speedup_x
FROM project_reporting.perf_test_queries t
JOIN project_reporting.query_perf_results b ON b.query_id = t.query_id AND b.run_label = 'before'
JOIN project_reporting.query_perf_results a ON a.query_id = t.query_id AND a.run_label = 'after'
ORDER BY t.query_id;

-- how much disk space each index takes
SELECT indexrelname AS index_name,
       relname      AS table_name,
       pg_size_pretty(pg_relation_size(indexrelid)) AS index_size
FROM pg_stat_user_indexes
WHERE schemaname = 'project_dw'
  AND relname IN ('fact_sales', 'fact_inventory_snapshot')
ORDER BY relname, indexrelname;
