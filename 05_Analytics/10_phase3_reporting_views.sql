-- Phase 3 views for the Power BI dashboard
-- vw_sales_detail is extra: one flat table so the slicers in Power BI are easy to set up
SET search_path = project_reporting;

-- one row per month, with growth vs last month and vs the same month last year
DROP VIEW IF EXISTS vw_monthly_sales;
CREATE VIEW vw_monthly_sales AS
WITH monthly AS (
    SELECT d.year,
           d.month_number,
           MIN(d.month_name)              AS month_name,
           SUM(f.net_revenue)             AS net_revenue,
           SUM(f.profit_amount)           AS profit,
           SUM(f.quantity)                AS units_sold,
           COUNT(DISTINCT f.order_id)     AS orders,
           COUNT(DISTINCT f.customer_key) AS customers
    FROM project_dw.fact_sales f
    JOIN project_dw.dim_date d ON d.date_key = f.date_key
    GROUP BY d.year, d.month_number
)
SELECT year,
       month_number,
       month_name,
       make_date(year, month_number, 1)                         AS month_start,
       to_char(make_date(year, month_number, 1), 'YYYY-MM')     AS year_month,
       net_revenue,
       profit,
       ROUND(100.0 * profit / NULLIF(net_revenue, 0), 2)        AS profit_margin_pct,
       units_sold,
       orders,
       customers,
       ROUND(net_revenue / NULLIF(orders, 0), 2)                AS avg_order_value,
       LAG(net_revenue) OVER (ORDER BY year, month_number)      AS prev_month_revenue,
       ROUND(100.0 * (net_revenue - LAG(net_revenue) OVER (ORDER BY year, month_number))
             / NULLIF(LAG(net_revenue) OVER (ORDER BY year, month_number), 0), 2)
                                                                AS mom_growth_pct,
       LAG(net_revenue, 12) OVER (ORDER BY year, month_number)  AS same_month_last_year,
       ROUND(100.0 * (net_revenue - LAG(net_revenue, 12) OVER (ORDER BY year, month_number))
             / NULLIF(LAG(net_revenue, 12) OVER (ORDER BY year, month_number), 0), 2)
                                                                AS yoy_growth_pct,
       SUM(net_revenue) OVER (PARTITION BY year ORDER BY month_number)
                                                                AS ytd_revenue
FROM monthly;

-- one row per customer, including the ones who never bought anything
-- value_tier: Platinum is the top 25% by spend, then Gold, Silver, Bronze
-- activity_status counts days from the last sale in the warehouse, not from today
DROP VIEW IF EXISTS vw_customer_analysis;
CREATE VIEW vw_customer_analysis AS
WITH last_day AS (
    SELECT MAX(d.full_date) AS max_date
    FROM project_dw.fact_sales f
    JOIN project_dw.dim_date d ON d.date_key = f.date_key
),
per_customer AS (
    SELECT f.customer_key,
           MIN(d.full_date)           AS first_order_date,
           MAX(d.full_date)           AS last_order_date,
           COUNT(DISTINCT f.order_id) AS orders,
           SUM(f.quantity)            AS units_bought,
           SUM(f.net_revenue)         AS revenue,
           SUM(f.profit_amount)       AS profit
    FROM project_dw.fact_sales f
    JOIN project_dw.dim_date d ON d.date_key = f.date_key
    GROUP BY f.customer_key
),
ranked AS (
    SELECT pc.*,
           NTILE(4) OVER (ORDER BY pc.revenue DESC) AS revenue_quartile
    FROM per_customer pc
)
SELECT c.customer_id,
       c.customer_name,
       c.gender,
       c.age_group,
       c.customer_segment,
       c.signup_date,
       r.first_order_date,
       r.last_order_date,
       COALESCE(r.orders, 0)       AS orders,
       COALESCE(r.units_bought, 0) AS units_bought,
       COALESCE(r.revenue, 0)      AS revenue,
       COALESCE(r.profit, 0)       AS profit,
       ROUND(r.revenue / NULLIF(r.orders, 0), 2) AS avg_order_value,
       (ld.max_date - r.last_order_date)         AS days_since_last_order,
       CASE r.revenue_quartile
            WHEN 1 THEN 'Platinum'
            WHEN 2 THEN 'Gold'
            WHEN 3 THEN 'Silver'
            WHEN 4 THEN 'Bronze'
            ELSE 'No Purchases'
       END AS value_tier,
       CASE
            WHEN r.last_order_date IS NULL                  THEN 'Never Bought'
            WHEN ld.max_date - r.last_order_date <= 90      THEN 'Active'
            WHEN ld.max_date - r.last_order_date <= 180     THEN 'At Risk'
            ELSE 'Lapsed'
       END AS activity_status
FROM project_dw.dim_customer c
LEFT JOIN ranked r ON r.customer_key = c.customer_key
CROSS JOIN last_day ld;

-- one row per product: sales, margin, ranks and share of its category
-- demand_trend compares the last 6 months with the 6 months before that
DROP VIEW IF EXISTS vw_product_performance;
CREATE VIEW vw_product_performance AS
WITH last_day AS (
    SELECT MAX(d.full_date) AS max_date
    FROM project_dw.fact_sales f
    JOIN project_dw.dim_date d ON d.date_key = f.date_key
),
per_product AS (
    SELECT f.product_key,
           COUNT(DISTINCT f.order_id) AS orders,
           SUM(f.quantity)            AS units_sold,
           SUM(f.net_revenue)         AS revenue,
           SUM(f.profit_amount)       AS profit,
           SUM(f.discount_amount)     AS discount_given,
           SUM(f.quantity) FILTER (WHERE d.full_date >  ld.max_date - INTERVAL '6 months')
                                      AS units_last_6m,
           SUM(f.quantity) FILTER (WHERE d.full_date <= ld.max_date - INTERVAL '6 months'
                                     AND d.full_date >  ld.max_date - INTERVAL '12 months')
                                      AS units_prev_6m
    FROM project_dw.fact_sales f
    JOIN project_dw.dim_date d ON d.date_key = f.date_key
    CROSS JOIN last_day ld
    GROUP BY f.product_key
)
SELECT p.product_id,
       p.product_name,
       p.brand,
       p.subcategory,
       p.category,
       p.unit_cost,
       p.list_price,
       p.is_active,
       COALESCE(pp.orders, 0)     AS orders,
       COALESCE(pp.units_sold, 0) AS units_sold,
       COALESCE(pp.revenue, 0)    AS revenue,
       COALESCE(pp.profit, 0)     AS profit,
       COALESCE(pp.discount_given, 0) AS discount_given,
       ROUND(100.0 * pp.profit / NULLIF(pp.revenue, 0), 2) AS profit_margin_pct,
       RANK() OVER (ORDER BY COALESCE(pp.revenue, 0) DESC)  AS revenue_rank_overall,
       RANK() OVER (PARTITION BY p.category ORDER BY COALESCE(pp.revenue, 0) DESC)
                                                            AS revenue_rank_in_category,
       ROUND(100.0 * COALESCE(pp.revenue, 0)
             / NULLIF(SUM(COALESCE(pp.revenue, 0)) OVER (PARTITION BY p.category), 0), 2)
                                                            AS share_of_category_pct,
       COALESCE(pp.units_last_6m, 0) AS units_last_6m,
       COALESCE(pp.units_prev_6m, 0) AS units_prev_6m,
       ROUND(100.0 * (COALESCE(pp.units_last_6m, 0) - pp.units_prev_6m)
             / NULLIF(pp.units_prev_6m, 0), 2)              AS demand_change_pct,
       CASE
            WHEN pp.units_prev_6m IS NULL OR pp.units_prev_6m = 0 THEN 'New / No History'
            WHEN COALESCE(pp.units_last_6m, 0) >= pp.units_prev_6m * 1.10 THEN 'Growing'
            WHEN COALESCE(pp.units_last_6m, 0) <= pp.units_prev_6m * 0.90 THEN 'Declining'
            ELSE 'Stable'
       END AS demand_trend
FROM project_dw.dim_product p
LEFT JOIN per_product pp ON pp.product_key = p.product_key;

-- one row per order line with every dimension column next to it
DROP VIEW IF EXISTS vw_sales_detail;
CREATE VIEW vw_sales_detail AS
SELECT f.order_id,
       f.order_line_number,
       d.full_date        AS order_date,
       d.year,
       d.quarter,
       d.month_number,
       d.month_name,
       d.day_name,
       d.is_weekend,
       c.customer_id,
       c.customer_segment,
       c.gender,
       c.age_group,
       p.product_id,
       p.product_name,
       p.brand,
       p.category,
       p.subcategory,
       r.city,
       r.province,
       r.region_zone,
       ch.channel_name,
       ch.channel_type,
       pr.promotion_name,
       pr.promotion_type,
       (f.promotion_key <> 0) AS on_promotion,      -- key 0 is "No Promotion"
       f.quantity,
       f.unit_price,
       f.gross_amount,
       f.discount_amount,
       f.net_revenue,
       f.cost_amount,
       f.profit_amount
FROM project_dw.fact_sales f
JOIN project_dw.dim_date      d  ON d.date_key       = f.date_key
JOIN project_dw.dim_customer  c  ON c.customer_key   = f.customer_key
JOIN project_dw.dim_product   p  ON p.product_key    = f.product_key
JOIN project_dw.dim_region    r  ON r.region_key     = f.region_key
JOIN project_dw.dim_channel   ch ON ch.channel_key   = f.channel_key
JOIN project_dw.dim_promotion pr ON pr.promotion_key = f.promotion_key;

-- quick check: row count of each new view
SELECT 'vw_monthly_sales'       AS view_name, COUNT(*) AS row_count FROM vw_monthly_sales
UNION ALL SELECT 'vw_customer_analysis',   COUNT(*) FROM vw_customer_analysis
UNION ALL SELECT 'vw_product_performance', COUNT(*) FROM vw_product_performance
UNION ALL SELECT 'vw_sales_detail',        COUNT(*) FROM vw_sales_detail;
