-- analytical queries on the star schema
-- simple SUM / AVG / COUNT first, then window functions (LAG, RANK, NTILE, running totals)
SET search_path = project_dw;

-- headline numbers: revenue, profit, orders, customers, average order value
SELECT SUM(f.net_revenue)                                    AS total_revenue,
       SUM(f.profit_amount)                                  AS total_profit,
       ROUND(100.0 * SUM(f.profit_amount) / SUM(f.net_revenue), 2) AS profit_margin_pct,
       COUNT(DISTINCT f.order_id)                            AS total_orders,
       COUNT(DISTINCT f.customer_key)                        AS active_customers,
       COUNT(*)                                              AS order_lines,
       SUM(f.quantity)                                       AS units_sold,
       ROUND(SUM(f.net_revenue) / COUNT(DISTINCT f.order_id), 2) AS avg_order_value,
       ROUND(AVG(f.quantity), 2)                             AS avg_units_per_line,
       ROUND(AVG(f.net_revenue), 2)                          AS avg_line_revenue
FROM fact_sales f;

-- monthly revenue and growth compared to the month before
WITH monthly AS (
    SELECT d.year, d.month_number, MIN(d.month_name) AS month_name,
           SUM(f.net_revenue) AS revenue
    FROM fact_sales f
    JOIN dim_date d ON d.date_key = f.date_key
    GROUP BY d.year, d.month_number
)
SELECT to_char(make_date(year, month_number, 1), 'YYYY-MM') AS month,
       month_name,
       revenue,
       LAG(revenue) OVER (ORDER BY year, month_number)      AS prev_month_revenue,
       ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY year, month_number))
             / NULLIF(LAG(revenue) OVER (ORDER BY year, month_number), 0), 2) AS growth_pct
FROM monthly
ORDER BY year, month_number;

-- revenue per year and growth over the year before
-- 2026 only has data up to 30 Oct, so we also compare Jan-Oct with Jan-Oct
WITH yearly AS (
    SELECT d.year,
           SUM(f.net_revenue)                                   AS revenue,
           SUM(f.net_revenue) FILTER (WHERE d.month_number <= 10) AS revenue_jan_oct,
           COUNT(DISTINCT f.order_id)                           AS orders,
           COUNT(DISTINCT f.customer_key)                       AS customers
    FROM fact_sales f
    JOIN dim_date d ON d.date_key = f.date_key
    GROUP BY d.year
)
SELECT year, revenue, orders, customers,
       ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY year))
             / NULLIF(LAG(revenue) OVER (ORDER BY year), 0), 2)                 AS yoy_growth_pct,
       revenue_jan_oct,
       ROUND(100.0 * (revenue_jan_oct - LAG(revenue_jan_oct) OVER (ORDER BY year))
             / NULLIF(LAG(revenue_jan_oct) OVER (ORDER BY year), 0), 2)         AS yoy_growth_jan_oct_pct
FROM yearly
ORDER BY year;

-- revenue per category and its share of the total
SELECT p.category,
       SUM(f.net_revenue)                       AS revenue,
       SUM(f.profit_amount)                     AS profit,
       ROUND(100.0 * SUM(f.profit_amount) / SUM(f.net_revenue), 2) AS margin_pct,
       ROUND(100.0 * SUM(f.net_revenue) / SUM(SUM(f.net_revenue)) OVER (), 2) AS revenue_share_pct,
       COUNT(DISTINCT f.order_id)               AS orders,
       ROUND(AVG(f.unit_price), 2)              AS avg_selling_price
FROM fact_sales f
JOIN dim_product p ON p.product_key = f.product_key
GROUP BY p.category
ORDER BY revenue DESC;

-- how much each category grew from 2024 to 2025
SELECT p.category,
       SUM(f.net_revenue) FILTER (WHERE d.year = 2024) AS revenue_2024,
       SUM(f.net_revenue) FILTER (WHERE d.year = 2025) AS revenue_2025,
       ROUND(100.0 * (SUM(f.net_revenue) FILTER (WHERE d.year = 2025)
                    - SUM(f.net_revenue) FILTER (WHERE d.year = 2024))
             / NULLIF(SUM(f.net_revenue) FILTER (WHERE d.year = 2024), 0), 2) AS growth_pct
FROM fact_sales f
JOIN dim_product p ON p.product_key = f.product_key
JOIN dim_date    d ON d.date_key    = f.date_key
GROUP BY p.category
ORDER BY growth_pct DESC;

-- top 10 products by revenue
-- grouped by product_id because a few products share the same name
SELECT *
FROM (
    SELECT p.product_id, p.product_name, p.category,
           SUM(f.net_revenue) AS revenue,
           SUM(f.quantity)    AS units,
           RANK() OVER (ORDER BY SUM(f.net_revenue) DESC) AS revenue_rank
    FROM fact_sales f
    JOIN dim_product p ON p.product_key = f.product_key
    GROUP BY p.product_id, p.product_name, p.category
) t
WHERE revenue_rank <= 10
ORDER BY revenue_rank;

-- best and worst seller in each category
WITH product_rev AS (
    SELECT p.category, p.product_id || ' ' || p.product_name AS product_name,
           SUM(f.net_revenue) AS revenue
    FROM fact_sales f
    JOIN dim_product p ON p.product_key = f.product_key
    GROUP BY p.category, p.product_id, p.product_name
),
ranked AS (
    SELECT *,
           RANK() OVER (PARTITION BY category ORDER BY revenue DESC) AS best_rank,
           RANK() OVER (PARTITION BY category ORDER BY revenue ASC)  AS worst_rank
    FROM product_rev
)
SELECT category,
       MAX(product_name) FILTER (WHERE best_rank = 1)  AS best_seller,
       MAX(revenue)      FILTER (WHERE best_rank = 1)  AS best_revenue,
       MAX(product_name) FILTER (WHERE worst_rank = 1) AS worst_seller,
       MAX(revenue)      FILTER (WHERE worst_rank = 1) AS worst_revenue
FROM ranked
GROUP BY category
ORDER BY category;

-- year-to-date running total and a 3 month moving average
WITH monthly AS (
    SELECT d.year, d.month_number, SUM(f.net_revenue) AS revenue
    FROM fact_sales f
    JOIN dim_date d ON d.date_key = f.date_key
    GROUP BY d.year, d.month_number
)
SELECT year, month_number, revenue,
       SUM(revenue) OVER (PARTITION BY year ORDER BY month_number)          AS ytd_revenue,
       ROUND(AVG(revenue) OVER (ORDER BY year, month_number
                                ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2) AS moving_avg_3m
FROM monthly
ORDER BY year, month_number;

-- how each region zone is doing
SELECT r.region_zone,
       COUNT(DISTINCT r.city)                         AS cities,
       SUM(f.net_revenue)                             AS revenue,
       SUM(f.profit_amount)                           AS profit,
       COUNT(DISTINCT f.order_id)                     AS orders,
       ROUND(SUM(f.net_revenue) / COUNT(DISTINCT f.order_id), 2) AS avg_order_value,
       ROUND(SUM(f.net_revenue) / COUNT(DISTINCT r.city), 2)     AS revenue_per_city
FROM fact_sales f
JOIN dim_region r ON r.region_key = f.region_key
GROUP BY r.region_zone
ORDER BY revenue DESC;

-- the 5 best and 5 worst cities
WITH city_rev AS (
    SELECT r.city, r.province, r.region_zone, SUM(f.net_revenue) AS revenue,
           RANK() OVER (ORDER BY SUM(f.net_revenue) DESC) AS rank_desc,
           RANK() OVER (ORDER BY SUM(f.net_revenue) ASC)  AS rank_asc
    FROM fact_sales f
    JOIN dim_region r ON r.region_key = f.region_key
    GROUP BY r.city, r.province, r.region_zone
)
SELECT CASE WHEN rank_desc <= 5 THEN 'Top 5' ELSE 'Bottom 5' END AS band,
       city, province, region_zone, revenue
FROM city_rev
WHERE rank_desc <= 5 OR rank_asc <= 5
ORDER BY revenue DESC;

-- channels: orders, basket size and average order value
WITH orders AS (
    SELECT f.order_id, ch.channel_name,
           SUM(f.net_revenue) AS order_value,
           SUM(f.quantity)    AS order_units,
           COUNT(*)           AS order_lines
    FROM fact_sales f
    JOIN dim_channel ch ON ch.channel_key = f.channel_key
    GROUP BY f.order_id, ch.channel_name
)
SELECT channel_name,
       COUNT(*)                     AS orders,
       SUM(order_value)             AS revenue,
       ROUND(AVG(order_value), 2)   AS avg_order_value,
       ROUND(AVG(order_units), 2)   AS avg_units_per_order,
       ROUND(AVG(order_lines), 2)   AS avg_lines_per_order,
       ROUND(100.0 * SUM(order_value) / SUM(SUM(order_value)) OVER (), 2) AS revenue_share_pct
FROM orders
GROUP BY channel_name
ORDER BY revenue DESC;

-- customer segments: how often they buy and how much they spend
SELECT c.customer_segment,
       COUNT(DISTINCT c.customer_key)                                    AS customers,
       COUNT(DISTINCT f.order_id)                                        AS orders,
       SUM(f.net_revenue)                                                AS revenue,
       ROUND(SUM(f.net_revenue) / COUNT(DISTINCT f.order_id), 2)         AS avg_order_value,
       ROUND(COUNT(DISTINCT f.order_id)::numeric / COUNT(DISTINCT c.customer_key), 2) AS orders_per_customer,
       ROUND(SUM(f.net_revenue) / COUNT(DISTINCT c.customer_key), 2)     AS revenue_per_customer
FROM fact_sales f
JOIN dim_customer c ON c.customer_key = f.customer_key
GROUP BY c.customer_segment
ORDER BY revenue DESC;

-- split customers into 4 equal groups by spend to see how concentrated revenue is
WITH cust AS (
    SELECT f.customer_key, SUM(f.net_revenue) AS revenue
    FROM fact_sales f
    GROUP BY f.customer_key
),
q AS (
    SELECT revenue, NTILE(4) OVER (ORDER BY revenue DESC) AS quartile
    FROM cust
)
SELECT quartile,
       CASE quartile WHEN 1 THEN 'Platinum' WHEN 2 THEN 'Gold'
                     WHEN 3 THEN 'Silver'   ELSE 'Bronze' END AS tier,
       COUNT(*)                AS customers,
       SUM(revenue)            AS revenue,
       ROUND(AVG(revenue), 2)  AS avg_revenue_per_customer,
       ROUND(100.0 * SUM(revenue) / SUM(SUM(revenue)) OVER (), 2) AS revenue_share_pct
FROM q
GROUP BY quartile
ORDER BY quartile;

-- do promoted lines sell more than normal ones?
SELECT CASE WHEN f.promotion_key = 0 THEN 'No Promotion' ELSE 'On Promotion' END AS promo_flag,
       COUNT(*)                          AS order_lines,
       ROUND(AVG(f.quantity), 2)         AS avg_units_per_line,
       ROUND(AVG(f.net_revenue), 2)      AS avg_revenue_per_line,
       SUM(f.discount_amount)            AS total_discount,
       ROUND(100.0 * SUM(f.profit_amount) / SUM(f.net_revenue), 2) AS margin_pct
FROM fact_sales f
GROUP BY 1
ORDER BY 1;

-- sales by day of the week
SELECT d.day_name,
       d.is_weekend,
       COUNT(DISTINCT f.order_id)          AS orders,
       SUM(f.net_revenue)                  AS revenue,
       ROUND(AVG(f.net_revenue), 2)        AS avg_line_revenue
FROM fact_sales f
JOIN dim_date d ON d.date_key = f.date_key
GROUP BY d.day_name, d.is_weekend, EXTRACT(ISODOW FROM d.full_date)
ORDER BY EXTRACT(ISODOW FROM d.full_date);
