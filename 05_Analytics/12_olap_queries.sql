-- OLAP queries: ROLLUP, CUBE, GROUPING SETS, then slice, dice, drill-down and pivot
-- GROUPING(col) is 1 on a subtotal row, so we use it to label those rows instead of showing NULL
SET search_path = project_dw;

-- ROLLUP region -> category -> product
-- gives product revenue, category totals, region totals and the grand total
-- product_id and product_name go in as one level since some names repeat
SELECT CASE
            WHEN GROUPING(r.region_zone) = 1 THEN 'Grand Total'
            WHEN GROUPING(p.category)    = 1 THEN 'Region Total'
            WHEN GROUPING(p.product_id)  = 1 THEN 'Category Total'
            ELSE 'Product Revenue'
       END                                              AS level,
       COALESCE(r.region_zone, 'ALL REGIONS')           AS region_zone,
       CASE WHEN GROUPING(p.category) = 1 THEN 'ALL CATEGORIES' ELSE p.category END AS category,
       CASE WHEN GROUPING(p.product_id) = 1 THEN 'ALL PRODUCTS'
            ELSE p.product_id || ' ' || p.product_name END AS product,
       SUM(f.net_revenue)                               AS revenue,
       SUM(f.quantity)                                  AS units_sold
FROM fact_sales f
JOIN dim_region  r ON r.region_key  = f.region_key
JOIN dim_product p ON p.product_key = f.product_key
GROUP BY ROLLUP (r.region_zone, p.category, (p.product_id, p.product_name))
ORDER BY GROUPING(r.region_zone), r.region_zone,
         GROUPING(p.category),    p.category,
         GROUPING(p.product_id), revenue DESC;

-- same rollup without the product level, much easier to read
SELECT COALESCE(r.region_zone, 'ALL REGIONS')    AS region_zone,
       COALESCE(p.category,    'ALL CATEGORIES') AS category,
       SUM(f.net_revenue)                        AS revenue
FROM fact_sales f
JOIN dim_region  r ON r.region_key  = f.region_key
JOIN dim_product p ON p.product_key = f.product_key
GROUP BY ROLLUP (r.region_zone, p.category)
ORDER BY GROUPING(r.region_zone), r.region_zone, GROUPING(p.category), revenue DESC;

-- rollup on geography: zone -> province -> city
SELECT CASE
            WHEN GROUPING(r.region_zone) = 1 THEN 'Grand Total'
            WHEN GROUPING(r.province)    = 1 THEN 'Zone Total'
            WHEN GROUPING(r.city)        = 1 THEN 'Province Total'
            ELSE 'City'
       END                    AS level,
       r.region_zone, r.province, r.city,
       SUM(f.net_revenue)     AS revenue,
       COUNT(DISTINCT f.order_id) AS orders
FROM fact_sales f
JOIN dim_region r ON r.region_key = f.region_key
GROUP BY ROLLUP (r.region_zone, r.province, r.city)
ORDER BY GROUPING(r.region_zone), r.region_zone,
         GROUPING(r.province), r.province,
         GROUPING(r.city), revenue DESC;

-- rollup on time: year -> quarter -> month
SELECT CASE
            WHEN GROUPING(d.year)         = 1 THEN 'Grand Total'
            WHEN GROUPING(d.quarter)      = 1 THEN 'Year Total'
            WHEN GROUPING(d.month_number) = 1 THEN 'Quarter Total'
            ELSE 'Month'
       END                  AS level,
       d.year, d.quarter, d.month_number,
       SUM(f.net_revenue)   AS revenue,
       SUM(f.profit_amount) AS profit
FROM fact_sales f
JOIN dim_date d ON d.date_key = f.date_key
GROUP BY ROLLUP (d.year, d.quarter, d.month_number)
ORDER BY GROUPING(d.year), d.year, GROUPING(d.quarter), d.quarter,
         GROUPING(d.month_number), d.month_number;

-- CUBE region x channel: every combination plus all the subtotals
SELECT CASE
            WHEN GROUPING(r.region_zone) = 1 AND GROUPING(ch.channel_name) = 1 THEN 'Grand Total'
            WHEN GROUPING(ch.channel_name) = 1 THEN 'Region Total'
            WHEN GROUPING(r.region_zone)   = 1 THEN 'Channel Total'
            ELSE 'Region x Channel'
       END                                          AS level,
       COALESCE(r.region_zone,   'ALL REGIONS')     AS region_zone,
       COALESCE(ch.channel_name, 'ALL CHANNELS')    AS channel,
       SUM(f.net_revenue)                           AS revenue,
       COUNT(DISTINCT f.order_id)                   AS orders,
       ROUND(SUM(f.net_revenue) / COUNT(DISTINCT f.order_id), 2) AS avg_order_value
FROM fact_sales f
JOIN dim_region  r  ON r.region_key   = f.region_key
JOIN dim_channel ch ON ch.channel_key = f.channel_key
GROUP BY CUBE (r.region_zone, ch.channel_name)
ORDER BY GROUPING(r.region_zone), r.region_zone, GROUPING(ch.channel_name), ch.channel_name;

-- a 3-way cube: segment x channel x year
SELECT COALESCE(c.customer_segment, 'ALL SEGMENTS') AS segment,
       COALESCE(ch.channel_name,    'ALL CHANNELS') AS channel,
       COALESCE(d.year::text,       'ALL YEARS')    AS year,
       GROUPING(c.customer_segment, ch.channel_name, d.year) AS grouping_id,
       SUM(f.net_revenue)                            AS revenue
FROM fact_sales f
JOIN dim_customer c  ON c.customer_key = f.customer_key
JOIN dim_channel  ch ON ch.channel_key = f.channel_key
JOIN dim_date     d  ON d.date_key     = f.date_key
GROUP BY CUBE (c.customer_segment, ch.channel_name, d.year)
ORDER BY grouping_id, segment, channel, year;

-- GROUPING SETS: revenue by year, by category, by channel and overall, all in one query
SELECT CASE
            WHEN GROUPING(d.year) = 0         THEN 'By Year'
            WHEN GROUPING(p.category) = 0     THEN 'By Category'
            WHEN GROUPING(ch.channel_name) = 0 THEN 'By Channel'
            ELSE 'Grand Total'
       END                                         AS summary,
       COALESCE(d.year::text, p.category, ch.channel_name, 'ALL') AS member,
       SUM(f.net_revenue)                          AS revenue
FROM fact_sales f
JOIN dim_date    d  ON d.date_key     = f.date_key
JOIN dim_product p  ON p.product_key  = f.product_key
JOIN dim_channel ch ON ch.channel_key = f.channel_key
GROUP BY GROUPING SETS ((d.year), (p.category), (ch.channel_name), ())
ORDER BY summary, revenue DESC;

-- roll-up and drill-down on the time hierarchy
-- up to year level
SELECT d.year, SUM(f.net_revenue) AS revenue
FROM fact_sales f JOIN dim_date d ON d.date_key = f.date_key
GROUP BY d.year
ORDER BY d.year;

-- down into the quarters of 2025, then the months of Q4
SELECT d.quarter, SUM(f.net_revenue) AS revenue
FROM fact_sales f JOIN dim_date d ON d.date_key = f.date_key
WHERE d.year = 2025
GROUP BY d.quarter
ORDER BY d.quarter;

SELECT d.month_number, d.month_name, SUM(f.net_revenue) AS revenue
FROM fact_sales f JOIN dim_date d ON d.date_key = f.date_key
WHERE d.year = 2025 AND d.quarter = 4
GROUP BY d.month_number, d.month_name
ORDER BY d.month_number;

-- slice: only the Mobile App channel
SELECT p.category, r.region_zone, SUM(f.net_revenue) AS revenue
FROM fact_sales f
JOIN dim_channel ch ON ch.channel_key = f.channel_key
JOIN dim_product p  ON p.product_key  = f.product_key
JOIN dim_region  r  ON r.region_key   = f.region_key
WHERE ch.channel_name = 'Mobile App'
GROUP BY p.category, r.region_zone
ORDER BY p.category, r.region_zone;

-- dice: online channels, North and Central, Dairy and Beverages, 2025 only
SELECT r.region_zone, ch.channel_name, p.category,
       SUM(f.net_revenue) AS revenue, SUM(f.quantity) AS units
FROM fact_sales f
JOIN dim_channel ch ON ch.channel_key = f.channel_key
JOIN dim_product p  ON p.product_key  = f.product_key
JOIN dim_region  r  ON r.region_key   = f.region_key
JOIN dim_date    d  ON d.date_key     = f.date_key
WHERE ch.channel_type = 'Online'
  AND r.region_zone IN ('North', 'Central')
  AND p.category    IN ('Dairy', 'Beverages')
  AND d.year = 2025
GROUP BY r.region_zone, ch.channel_name, p.category
ORDER BY r.region_zone, ch.channel_name, p.category;

-- pivot: categories down the side, channels across the top
SELECT COALESCE(p.category, 'TOTAL') AS category,
       SUM(f.net_revenue) FILTER (WHERE ch.channel_name = 'In-Store')   AS in_store,
       SUM(f.net_revenue) FILTER (WHERE ch.channel_name = 'Website')    AS website,
       SUM(f.net_revenue) FILTER (WHERE ch.channel_name = 'Mobile App') AS mobile_app,
       SUM(f.net_revenue)                                               AS total
FROM fact_sales f
JOIN dim_product p  ON p.product_key  = f.product_key
JOIN dim_channel ch ON ch.channel_key = f.channel_key
GROUP BY ROLLUP (p.category)
ORDER BY GROUPING(p.category), total DESC;
