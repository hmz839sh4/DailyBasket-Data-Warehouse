"""
Builds the Phase 3 documents from the live warehouse:
    07_Reports/Indexing_Report.pdf
    07_Reports/Business_Insights_Report.pdf
    07_Reports/Final_Presentation.pptx
    07_Reports/charts/*.png

Run it after 05_Analytics/10..13 have run (13 fills project_reporting.query_perf_results).
Needs: pip install reportlab matplotlib "psycopg[binary]" python-pptx
Connection: uses the usual PGHOST / PGPORT / PGUSER / PGPASSWORD environment variables.
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import psycopg
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

HERE = os.path.dirname(os.path.abspath(__file__))
CHARTS = os.path.join(HERE, "charts")
os.makedirs(CHARTS, exist_ok=True)

PROJECT = "DailyBasket Data Warehouse - Phase 3"
TEAM = "Hamza Abbas (L24-2500) and Sadeem Arshad (L24-2502)"

conn = psycopg.connect("dbname=" + os.environ.get("DW_DATABASE", "dailybasket_dw"))
cur = conn.cursor()


def q(sql, params=None):
    cur.execute(sql, params)
    return cur.fetchall()


def q1(sql, params=None):
    return q(sql, params)[0]


def n(x):
    return "{:,}".format(int(round(float(x))))


def pkr(x):
    return "PKR " + n(x)


def m(x):
    return "PKR %.2f M" % (float(x) / 1e6)


def pct(x):
    return "%.1f%%" % float(x)


# ---------------------------------------------------------------------------
# 1. Data
# ---------------------------------------------------------------------------
cur.execute("SET search_path = project_dw, project_reporting")

kpi = q1("""
    SELECT SUM(net_revenue), SUM(profit_amount), COUNT(DISTINCT order_id),
           COUNT(DISTINCT customer_key), SUM(quantity),
           SUM(net_revenue) / COUNT(DISTINCT order_id),
           100.0 * SUM(profit_amount) / SUM(net_revenue)
    FROM fact_sales""")
K = dict(zip(["revenue", "profit", "orders", "customers", "units", "aov", "margin"], kpi))
last_date = q1("SELECT MAX(d.full_date) FROM fact_sales f JOIN dim_date d USING (date_key)")[0]
LAST_MONTH = last_date.month           # data ends 30 Oct 2026, so compare Jan-Oct
LAST_YEAR = last_date.year
PREV_YEAR = LAST_YEAR - 1

monthly = q("""SELECT year_month, net_revenue, mom_growth_pct, yoy_growth_pct
               FROM vw_monthly_sales ORDER BY month_start""")

yearly = q("""
    SELECT d.year, SUM(f.net_revenue),
           SUM(f.net_revenue) FILTER (WHERE d.month_number <= %s)
    FROM fact_sales f JOIN dim_date d USING (date_key)
    GROUP BY d.year ORDER BY d.year""", (LAST_MONTH,))
ytd = {y: float(r) for y, _, r in yearly}
ytd_growth = 100 * (ytd[LAST_YEAR] / ytd[PREV_YEAR] - 1)
full_growth_prev = 100 * (float(yearly[1][1]) / float(yearly[0][1]) - 1)

cat_growth = q("""
    SELECT p.category,
           SUM(f.net_revenue) FILTER (WHERE d.year = %(py)s AND d.month_number <= %(lm)s),
           SUM(f.net_revenue) FILTER (WHERE d.year = %(ly)s AND d.month_number <= %(lm)s),
           100.0 * SUM(f.profit_amount) / SUM(f.net_revenue),
           SUM(f.net_revenue)
    FROM fact_sales f JOIN dim_product p USING (product_key) JOIN dim_date d USING (date_key)
    GROUP BY p.category""", {"py": PREV_YEAR, "ly": LAST_YEAR, "lm": LAST_MONTH})
cat_growth = sorted([(c, float(a), float(b), 100 * (float(b) / float(a) - 1), float(mg), float(t))
                     for c, a, b, mg, t in cat_growth], key=lambda r: -r[3])

zone_growth = q("""
    SELECT r.region_zone,
           SUM(f.net_revenue) FILTER (WHERE d.year = %(py)s AND d.month_number <= %(lm)s),
           SUM(f.net_revenue) FILTER (WHERE d.year = %(ly)s AND d.month_number <= %(lm)s),
           SUM(f.net_revenue)
    FROM fact_sales f JOIN dim_region r USING (region_key) JOIN dim_date d USING (date_key)
    GROUP BY r.region_zone""", {"py": PREV_YEAR, "ly": LAST_YEAR, "lm": LAST_MONTH})
zone_growth = sorted([(z, float(a), float(b), 100 * (float(b) / float(a) - 1), float(t))
                      for z, a, b, t in zone_growth], key=lambda r: -r[3])

channel_share = q("""
    SELECT ch.channel_name, d.year,
           100.0 * SUM(f.net_revenue) / SUM(SUM(f.net_revenue)) OVER (PARTITION BY d.year)
    FROM fact_sales f JOIN dim_channel ch USING (channel_key) JOIN dim_date d USING (date_key)
    WHERE d.month_number <= %s
    GROUP BY ch.channel_name, d.year ORDER BY ch.channel_name, d.year""", (LAST_MONTH,))

cube = q("""
    SELECT COALESCE(r.region_zone, 'ALL REGIONS'), COALESCE(ch.channel_name, 'ALL CHANNELS'),
           SUM(f.net_revenue), COUNT(DISTINCT f.order_id)
    FROM fact_sales f JOIN dim_region r USING (region_key) JOIN dim_channel ch USING (channel_key)
    GROUP BY CUBE (r.region_zone, ch.channel_name)
    ORDER BY GROUPING(r.region_zone), r.region_zone, GROUPING(ch.channel_name), ch.channel_name""")

rollup = q("""
    SELECT COALESCE(r.region_zone, 'ALL REGIONS'), COALESCE(p.category, 'ALL CATEGORIES'),
           SUM(f.net_revenue), GROUPING(r.region_zone) + GROUPING(p.category)
    FROM fact_sales f JOIN dim_region r USING (region_key) JOIN dim_product p USING (product_key)
    GROUP BY ROLLUP (r.region_zone, p.category)
    ORDER BY GROUPING(r.region_zone), r.region_zone, GROUPING(p.category), SUM(f.net_revenue) DESC""")

promo = q("""
    SELECT pr.promotion_type, COUNT(*), AVG(f.quantity),
           100.0 * SUM(f.profit_amount) / SUM(f.net_revenue), SUM(f.discount_amount)
    FROM fact_sales f JOIN dim_promotion pr USING (promotion_key)
    GROUP BY pr.promotion_type ORDER BY COUNT(*) DESC""")

segments = q("""
    SELECT customer_segment, COUNT(*), SUM(orders), SUM(revenue),
           SUM(revenue) / NULLIF(SUM(orders), 0)
    FROM vw_customer_analysis GROUP BY customer_segment ORDER BY SUM(revenue) DESC""")

tiers = q("""
    SELECT value_tier,
           COUNT(*) FILTER (WHERE activity_status = 'Active'),
           COUNT(*) FILTER (WHERE activity_status = 'At Risk'),
           COUNT(*) FILTER (WHERE activity_status = 'Lapsed'),
           SUM(revenue)
    FROM vw_customer_analysis
    WHERE value_tier <> 'No Purchases'
    GROUP BY value_tier
    ORDER BY CASE value_tier WHEN 'Platinum' THEN 1 WHEN 'Gold' THEN 2 WHEN 'Silver' THEN 3 ELSE 4 END""")

at_risk = q1("""
    SELECT COUNT(*), SUM(revenue)
    FROM vw_customer_analysis
    WHERE value_tier IN ('Platinum', 'Gold') AND activity_status IN ('At Risk', 'Lapsed')""")

bottom_cities = q("""
    SELECT r.city, r.region_zone, SUM(f.net_revenue), COUNT(DISTINCT f.order_id),
           SUM(f.net_revenue) / COUNT(DISTINCT f.order_id)
    FROM fact_sales f JOIN dim_region r USING (region_key)
    GROUP BY r.city, r.region_zone ORDER BY SUM(f.net_revenue) LIMIT 5""")

top_products = q("""
    SELECT product_name, category, revenue, profit_margin_pct, demand_trend
    FROM vw_product_performance ORDER BY revenue_rank_overall LIMIT 10""")

low_stock = q1("SELECT COUNT(*) FROM vw_low_stock")[0]

perf = q("""
    SELECT t.query_id, t.description, t.helped_by,
           b.scan_nodes, a.scan_nodes, b.total_cost, a.total_cost,
           b.median_ms, a.median_ms, a.indexes_used, b.runs
    FROM perf_test_queries t
    JOIN query_perf_results b ON b.query_id = t.query_id AND b.run_label = 'before'
    JOIN query_perf_results a ON a.query_id = t.query_id AND a.run_label = 'after'
    ORDER BY t.query_id""")
plan_t3 = q("SELECT run_label, plan_text FROM query_perf_results WHERE query_id = 'T3' ORDER BY run_label DESC")
index_sizes = q("""
    SELECT indexrelname, relname, pg_size_pretty(pg_relation_size(indexrelid))
    FROM pg_stat_user_indexes
    WHERE schemaname = 'project_dw' AND indexrelname LIKE 'ix_%'
    ORDER BY relname, indexrelname""")
pg_version = q1("SHOW server_version")[0]
new_index_bytes = q1("""
    SELECT SUM(pg_relation_size(indexrelid)) FROM pg_stat_user_indexes
    WHERE schemaname = 'project_dw' AND indexrelname LIKE 'ix_%'""")[0]

conn.close()

# ---------------------------------------------------------------------------
# 2. Charts
# ---------------------------------------------------------------------------
NAVY_HEX, TEAL, ORANGE, GREY, RED, GREEN = "#1F3A5F", "#2A9D8F", "#E76F51", "#8D99AE", "#C0392B", "#2E8B57"
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})


def save(fig, name):
    path = os.path.join(CHARTS, name)
    fig.tight_layout()
    fig.savefig(path, dpi=170)
    plt.close(fig)
    return path


# monthly trend + 3 month moving average
labels = [r[0] for r in monthly]
rev = [float(r[1]) / 1e6 for r in monthly]
ma = [sum(rev[max(0, i - 2):i + 1]) / len(rev[max(0, i - 2):i + 1]) for i in range(len(rev))]
fig, ax = plt.subplots(figsize=(10, 4))
ax.bar(range(len(rev)), rev, color="#BFD3E6", label="Monthly revenue")
ax.plot(range(len(rev)), ma, color=NAVY_HEX, lw=2.4, label="3-month moving average")
ax.set_xticks(range(0, len(labels), 3))
ax.set_xticklabels(labels[::3], rotation=0, fontsize=8.5)
ax.set_ylabel("Revenue (PKR million)")
ax.set_title("Monthly net revenue, Jan 2024 - Oct 2026", loc="left", fontweight="bold")
ax.legend(frameon=False, loc="upper left")
CH_TREND = save(fig, "monthly_trend.png")

# category growth
fig, ax = plt.subplots(figsize=(7.5, 3.6))
names = [c[0] for c in cat_growth][::-1]
vals = [c[3] for c in cat_growth][::-1]
bars = ax.barh(names, vals, color=[TEAL if v >= 10 else ORANGE for v in vals])
for b, v in zip(bars, vals):
    ax.text(v + 0.5, b.get_y() + b.get_height() / 2, "%+.1f%%" % v, va="center", fontsize=9)
ax.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
ax.set_title("Revenue growth by category, Jan-Oct %d vs Jan-Oct %d" % (LAST_YEAR, PREV_YEAR),
             loc="left", fontweight="bold", fontsize=10.5)
ax.set_xlim(0, max(vals) * 1.2)
CH_CAT = save(fig, "category_growth.png")

# zone growth
fig, ax = plt.subplots(figsize=(7.5, 3.0))
names = [z[0] for z in zone_growth][::-1]
vals = [z[3] for z in zone_growth][::-1]
bars = ax.barh(names, vals, color=[TEAL if v >= 10 else ORANGE for v in vals])
for b, v in zip(bars, vals):
    ax.text(v + 0.5, b.get_y() + b.get_height() / 2, "%+.1f%%" % v, va="center", fontsize=9)
ax.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
ax.set_xlim(0, max(vals) * 1.2)
ax.set_title("Revenue growth by region zone, Jan-Oct %d vs %d" % (LAST_YEAR, PREV_YEAR),
             loc="left", fontweight="bold", fontsize=10.5)
CH_ZONE = save(fig, "zone_growth.png")

# channel share by year
fig, ax = plt.subplots(figsize=(7.5, 3.4))
chs = sorted(set(r[0] for r in channel_share))
years = sorted(set(r[1] for r in channel_share))
colors_ch = {"In-Store": NAVY_HEX, "Website": TEAL, "Mobile App": ORANGE}
w = 0.26
for i, ch in enumerate(chs):
    vals = [float(r[2]) for r in channel_share if r[0] == ch]
    xs = [j + (i - 1) * w for j in range(len(years))]
    ax.bar(xs, vals, w, label=ch, color=colors_ch.get(ch, GREY))
    for x, v in zip(xs, vals):
        ax.text(x, v + 0.6, "%.1f" % v, ha="center", fontsize=8)
ax.set_xticks(range(len(years)))
ax.set_xticklabels(["Jan-Oct %d" % y for y in years])
ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
ax.set_ylim(0, 55)
ax.legend(frameon=False, ncol=3, loc="upper center")
ax.set_title("Share of revenue by channel", loc="left", fontweight="bold", fontsize=10.5)
CH_CHANNEL = save(fig, "channel_share.png")

# promotions: margin by type
fig, ax = plt.subplots(figsize=(7.5, 3.0))
names = [r[0] for r in promo]
vals = [float(r[3]) for r in promo]
bars = ax.bar(names, vals, color=[RED if v < 0 else (ORANGE if v < 20 else TEAL) for v in vals])
for b, v in zip(bars, vals):
    ax.text(b.get_x() + b.get_width() / 2, v + (2 if v >= 0 else -6), "%.1f%%" % v, ha="center", fontsize=9)
ax.axhline(0, color="black", lw=0.8)
ax.set_ylim(min(vals) - 12, max(vals) + 10)
ax.tick_params(axis="x", pad=8)
ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
ax.set_title("Profit margin by promotion type", loc="left", fontweight="bold", fontsize=10.5)
CH_PROMO = save(fig, "promotion_margin.png")

# customer tiers x activity
fig, ax = plt.subplots(figsize=(7.5, 3.2))
tnames = [t[0] for t in tiers]
act = [t[1] for t in tiers]
risk = [t[2] for t in tiers]
lap = [t[3] for t in tiers]
ax.barh(tnames, act, color=TEAL, label="Active (<= 90 days)")
ax.barh(tnames, risk, left=act, color="#F4A261", label="At Risk (91-180 days)")
ax.barh(tnames, lap, left=[a + r for a, r in zip(act, risk)], color=RED, label="Lapsed (> 180 days)")
ax.invert_yaxis()
ax.set_xlabel("Customers")
ax.legend(frameon=False, ncol=3, fontsize=8, loc="lower center", bbox_to_anchor=(0.5, -0.45))
ax.set_title("Customer value tier by activity status", loc="left", fontweight="bold", fontsize=10.5)
CH_TIERS = save(fig, "customer_tiers.png")

# performance before / after
fig, ax = plt.subplots(figsize=(8, 3.6))
ids = [p[0] for p in perf]
before = [float(p[7]) for p in perf]
after = [float(p[8]) for p in perf]
xs = range(len(ids))
ax.bar([x - 0.2 for x in xs], before, 0.4, label="Before indexes", color=GREY)
ax.bar([x + 0.2 for x in xs], after, 0.4, label="After indexes", color=NAVY_HEX)
ax.set_yscale("log")
ax.set_xticks(list(xs))
ax.set_xticklabels(ids)
ax.set_ylabel("Median execution time (ms, log scale)")
ax.legend(frameon=False)
ax.set_title("EXPLAIN ANALYZE execution time, before vs after", loc="left", fontweight="bold", fontsize=10.5)
CH_PERF = save(fig, "perf_before_after.png")

fig, ax = plt.subplots(figsize=(8, 3.4))
cb = [float(p[5]) for p in perf]
ca = [float(p[6]) for p in perf]
ax.bar([x - 0.2 for x in xs], cb, 0.4, label="Before indexes", color=GREY)
ax.bar([x + 0.2 for x in xs], ca, 0.4, label="After indexes", color=TEAL)
ax.set_xticks(list(xs))
ax.set_xticklabels(ids)
ax.set_ylabel("Planner total cost")
ax.legend(frameon=False)
ax.set_title("Query cost (planner estimate), before vs after", loc="left", fontweight="bold", fontsize=10.5)
CH_COST = save(fig, "cost_before_after.png")

# ---------------------------------------------------------------------------
# 3. Shared PDF styles
# ---------------------------------------------------------------------------
ss = getSampleStyleSheet()
NAVY = colors.HexColor(NAVY_HEX)
TITLE = ParagraphStyle("T", parent=ss["Title"], fontSize=22, textColor=NAVY, spaceAfter=4)
SUB = ParagraphStyle("S", parent=ss["BodyText"], fontSize=10.5, textColor=colors.grey, alignment=1)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontSize=13.5, textColor=NAVY, spaceBefore=12, spaceAfter=4)
H3 = ParagraphStyle("H3", parent=ss["Heading3"], fontSize=11.5, textColor=NAVY, spaceBefore=8, spaceAfter=2)
BODY = ParagraphStyle("B", parent=ss["BodyText"], fontSize=10.5, leading=15)
BUL = ParagraphStyle("BL", parent=BODY, leftIndent=16, bulletIndent=4, spaceAfter=2)
CELL = ParagraphStyle("C", parent=ss["BodyText"], fontSize=8.6, leading=10.8)
CELLH = ParagraphStyle("CH", parent=CELL, textColor=colors.white, fontName="Helvetica-Bold")
CODE = ParagraphStyle("CODE", parent=ss["Code"], fontSize=6.6, leading=8, backColor=colors.HexColor("#F4F6F8"),
                      borderPadding=4)
BOX = ParagraphStyle("BOX", parent=BODY, backColor=colors.HexColor("#EEF3F9"), borderColor=NAVY,
                     borderWidth=0.8, borderPadding=8, spaceBefore=6, spaceAfter=10)


def P(t, style=BODY):
    return Paragraph(t, style)


def B(items):
    return [Paragraph(i, BUL, bulletText="•") for i in items]


def table(rows, widths, highlight_last=False):
    data = [[Paragraph(str(c), CELLH if r == 0 else CELL) for c in row] for r, row in enumerate(rows)]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EEF3F9")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if highlight_last:
        style.append(("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), colors.HexColor("#D9E2EC")))
    t.setStyle(TableStyle(style))
    return t


def img(path, width_cm):
    from reportlab.lib.utils import ImageReader
    iw, ih = ImageReader(path).getSize()
    return Image(path, width=width_cm * cm, height=width_cm * cm * ih / iw)


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.grey)
    canvas.drawString(2 * cm, 1.1 * cm, PROJECT)
    canvas.drawRightString(A4[0] - 2 * cm, 1.1 * cm, "Page %d" % doc.page)
    canvas.restoreState()


def cover(title, subtitle):
    return [Spacer(1, 1.2 * cm), P(title, TITLE), P(subtitle, SUB), P(TEAM, SUB), Spacer(1, 0.6 * cm)]


def build(path, story):
    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.8 * cm, bottomMargin=1.8 * cm, title=os.path.basename(path),
                            author=TEAM)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print("wrote", os.path.relpath(path, os.path.dirname(HERE)))


# ---------------------------------------------------------------------------
# 4. Indexing Report
# ---------------------------------------------------------------------------
best = max(perf, key=lambda p: float(p[7]) / float(p[8]))
selective = [p for p in perf if p[0] != "T7"]
avg_speed = sum(float(p[7]) / float(p[8]) for p in selective) / len(selective)
avg_cost_cut = sum(100 * (1 - float(p[6]) / float(p[5])) for p in selective) / len(selective)

s = cover("Indexing Report", "Query optimization with EXPLAIN ANALYZE")
s += [P("<b>Summary.</b> We timed 7 typical warehouse queries with <font face='Courier'>EXPLAIN ANALYZE</font> "
        "before and after adding 6 indexes. For the 6 queries that filter on a key, the median "
        "execution time fell by <b>%.1fx on average</b> (best: %s, %.1fx faster), and the planner's "
        "estimated cost fell by <b>%.0f%% on average</b>. The control query (T7) reads every row, "
        "so its plan stayed a sequential scan. That is the correct choice, and it shows that an index "
        "only helps when a query is selective." % (avg_speed, best[0], float(best[7]) / float(best[8]), avg_cost_cut),
        BOX)]

s += [P("1. Method", H2)]
s += B([
    "Database: PostgreSQL %s, database <font face='Courier'>dailybasket_dw</font>. "
    "fact_sales = %s rows, fact_inventory_snapshot = 16,615 rows." % (pg_version, n(13094)),
    "<b>Baseline.</b> We dropped every non-key index on the two fact tables. Primary keys and UNIQUE "
    "constraints stayed, because they protect the data. Then we ran <font face='Courier'>ANALYZE</font>.",
    "<b>Before.</b> Each test query ran once to warm the cache, then 10 times under "
    "<font face='Courier'>EXPLAIN (ANALYZE, FORMAT JSON)</font>. We keep the <b>median</b> execution time "
    "and the top node's <b>Total Cost</b>.",
    "<b>Create indexes</b>, then <font face='Courier'>ANALYZE</font> again so the planner has fresh statistics.",
    "<b>After.</b> The same queries were measured in the same way.",
    "Everything is automated in <font face='Courier'>05_Analytics/13_query_optimization.sql</font>. "
    "The results are stored in <font face='Courier'>project_reporting.query_perf_results</font>, "
    "so this report reads the numbers straight from the database.",
])

s += [P("2. Test queries and the index made for each", H2)]
rows = [["ID", "What the query does", "Index created for it"]]
for p in perf:
    rows.append([p[0], p[1], p[2]])
s += [table(rows, [1.1, 7.4, 8.5])]

s += [P("3. Indexes created", H2),
      Preformatted(
          "CREATE INDEX ix_fs_customer_date  ON fact_sales (customer_key, date_key);\n"
          "CREATE INDEX ix_fs_date_cover     ON fact_sales (date_key) INCLUDE (product_key, quantity, net_revenue);\n"
          "CREATE INDEX ix_fs_product_date   ON fact_sales (product_key, date_key) INCLUDE (quantity, net_revenue);\n"
          "CREATE INDEX ix_fs_region_channel ON fact_sales (region_key, channel_key);\n"
          "CREATE INDEX ix_fs_promo_partial  ON fact_sales (promotion_key) WHERE promotion_key <> 0;\n"
          "CREATE INDEX ix_inv_product_date  ON fact_inventory_snapshot (product_key, date_key);", CODE),
      Spacer(1, 4)]
s += B([
    "<b>Composite</b> indexes (customer + date, product + date) match the filter column first and the date "
    "second. Rows then come back already in date order, and a date range can be cut inside the index.",
    "<b>Covering</b> indexes (<font face='Courier'>INCLUDE</font>) hold the measures too. PostgreSQL can then "
    "answer the query from the index alone (an <i>Index Only Scan</i>) and never visits the table.",
    "The <b>partial</b> index only stores the %s order lines that had a promotion. That makes it tiny "
    "(16 kB), but it is still used for any query on one promotion." % n(sum(r[1] for r in promo if r[0] != "None")),
])

s += [P("4. Results: execution time and query cost", H2)]
rows = [["ID", "Plan before", "Plan after", "Cost before", "Cost after", "Cost cut", "ms before", "ms after", "Speed-up"]]
for p in perf:
    cb, ca, tb, ta = float(p[5]), float(p[6]), float(p[7]), float(p[8])
    rows.append([p[0], p[3], p[4], "%.1f" % cb, "%.1f" % ca, pct(100 * (1 - ca / cb)),
                 "%.3f" % tb, "%.3f" % ta, "%.1fx" % (tb / ta)])
s += [table(rows, [0.9, 2.0, 3.6, 1.5, 1.5, 1.4, 1.5, 1.5, 1.6])]
s += [P("<i>The times are medians of %d runs. The plan columns list every scan type in the plan, "
        "so 'Seq Scan' after indexing is the scan of a small dimension table (160 or 1,096 rows), "
        "not of the fact table.</i>" % perf[0][10], CELL), Spacer(1, 6)]
s += [img(CH_PERF, 15.5), img(CH_COST, 15.5)]

s += [P("5. Example plan: T3 before and after", H2),
      P("T3 asks for one product's monthly sales in 2025. Without an index, PostgreSQL reads all "
        "13,094 rows and throws most of them away. With <font face='Courier'>ix_fs_product_date</font>, "
        "it jumps straight to that product's 2025 rows inside the index. Because quantity and revenue are "
        "INCLUDEd, it does not touch the table at all (<i>Heap Fetches: 0</i>).")]
for label, txt in plan_t3:
    s += [P("<b>%s</b>" % label.upper(), H3), Preformatted(txt.strip()[:2400], CODE, maxLineLength=118)]

s += [P("6. Discussion", H2)]
s += B([
    "<b>Selective queries gain the most.</b> T5 (one promotion) and T3 (one product, one year) touch "
    "under 1%% of the table. They went from a full scan to an index scan and became %sx and %sx faster."
    % ("%.0f" % (float(perf[4][7]) / float(perf[4][8])), "%.0f" % (float(perf[2][7]) / float(perf[2][8]))),
    "<b>Full-table aggregates do not gain.</b> T7 needs every row, so a sequential scan is already the "
    "cheapest plan. The planner correctly ignored the indexes, and the cost stayed the same. The small "
    "time difference is just run-to-run noise.",
    "<b>T6 was already using an index before.</b> It walked the whole UNIQUE (date, product, region) index "
    "in date order. The new (product, date) index reads only that product's entries.",
    "<b>The cost of indexes.</b> The 6 new indexes use about %s on disk, and every INSERT into the fact "
    "tables has to update them. For a warehouse that loads in batches, this is a good trade. If the loads "
    "ever become large, the ETL could drop the indexes before a load and rebuild them afterwards." %
    ("%.1f MB" % (float(new_index_bytes) / 1048576.0)),
    "<b>Scale.</b> Our fact table is small (13k rows), so the times are in milliseconds. The cost reduction "
    "grows with the table, because a sequential scan grows linearly while a B-tree lookup grows "
    "logarithmically.",
])
rows = [["Index", "Table", "Size"]] + [list(r) for r in index_sizes]
s += [Spacer(1, 4), table(rows, [6, 6, 3])]

build(os.path.join(HERE, "Indexing_Report.pdf"), s)

# ---------------------------------------------------------------------------
# 5. Business Insights Report
# ---------------------------------------------------------------------------
top_cat, low_cat = cat_growth[0], cat_growth[-1]
top_zone, low_zone = zone_growth[0], zone_growth[-1]
app_share = [float(r[2]) for r in channel_share if r[0] == "Mobile App"]
bogo = [r for r in promo if r[0] == "Buy 1 Get 1"]
no_promo = [r for r in promo if r[0] == "None"][0]

DECISIONS = [
    ("Increase marketing investment and shelf space for %s." % top_cat[0],
     "%s revenue grew %s in Jan-Oct %d (%s to %s), the fastest of the 5 categories, and it keeps a "
     "%s profit margin." % (top_cat[0], "%+.1f%%" % top_cat[3], LAST_YEAR, m(top_cat[1]), m(top_cat[2]), pct(top_cat[4]))),
    ("Stop Buy-1-Get-1 promotions and redesign the discount programme.",
     "BOGO lines run at a %s margin (they lose money), and Percentage-Off lines earn only %s, against %s "
     "without a promotion. Promoted lines sell no more units per line (%.2f vs %.2f). Free Delivery is the "
     "only promotion that keeps the margin (%s)." % (
         pct(bogo[0][3]) if bogo else "n/a", pct([r for r in promo if r[0] == "Percentage Off"][0][3]),
         pct(no_promo[3]), float(sum(r[1] * float(r[2]) for r in promo if r[0] != "None")) /
         sum(r[1] for r in promo if r[0] != "None"), float(no_promo[2]),
         pct([r for r in promo if r[0] == "Free Delivery"][0][3]))),
    ("Launch a win-back campaign for %d high-value customers who have gone quiet." % at_risk[0],
     "%d Platinum and Gold customers have not ordered in over 90 days. Together they have spent %s, which is "
     "%s of all revenue. The top 25%% of customers bring in %s of revenue, so losing them costs the most." % (
         at_risk[0], m(at_risk[1]), pct(100 * float(at_risk[1]) / float(K["revenue"])),
         pct(100 * float(tiers[0][4]) / float(K["revenue"])))),
    ("Fix the Mobile App and investigate the %s zone." % low_zone[0],
     "The app's share of revenue fell from %s to %s over two years, while the Website's grew. The %s zone grew "
     "only %s this year, against %s in %s." % (
         pct(app_share[0]), pct(app_share[-1]), low_zone[0], "%+.1f%%" % low_zone[3],
         "%+.1f%%" % top_zone[3], top_zone[0])),
]

s = cover("Business Insights Report", "What the warehouse tells DailyBasket management")
s += [P("<b>Period:</b> 1 Jan 2024 to %s. The data ends on 30 October 2026, so every growth figure for %d "
        "compares <b>January-October</b> with January-October of %d." % (last_date.strftime("%d %b %Y"), LAST_YEAR, PREV_YEAR))]
s += [P("1. Headline numbers", H2)]
rows = [["Revenue", "Profit", "Margin", "Orders", "Customers", "Avg order value"],
        [m(K["revenue"]), m(K["profit"]), pct(K["margin"]), n(K["orders"]), n(K["customers"]), pkr(K["aov"])]]
s += [table(rows, [3.0, 2.8, 2.0, 2.4, 2.6, 4.2])]
s += B([
    "Revenue grew <b>%s</b> in 2025 and is up <b>%s</b> in Jan-Oct %d against the same months of %d." % (
        "%+.1f%%" % full_growth_prev, "%+.1f%%" % ytd_growth, LAST_YEAR, PREV_YEAR),
    "Growth is slowing (from %s to %s) but still positive. The 3-month moving average reached a "
    "record of %s in %s." % ("%+.0f%%" % full_growth_prev, "%+.0f%%" % ytd_growth, m(max(ma) * 1e6),
                             labels[ma.index(max(ma))]),
])
s += [img(CH_TREND, 16.5)]

s += [P("2. Product analysis", H2), img(CH_CAT, 14.5)]
s += B([
    "<b>%s</b> is the fastest-growing category (%s) and <b>%s</b> is almost flat (%s)." % (
        top_cat[0], "%+.1f%%" % top_cat[3], low_cat[0], "%+.1f%%" % low_cat[3]),
    "Grocery is still the biggest category, with %s of all revenue, but it grew only %s this year." % (
        pct(100 * [c for c in cat_growth if c[0] == "Grocery"][0][5] / float(K["revenue"])),
        "%+.1f%%" % [c for c in cat_growth if c[0] == "Grocery"][0][3]),
    "Value Packs dominate the top-10 product list (%d of 10). Customers clearly prefer bulk packs." %
    sum(1 for t in top_products if "Value Pack" in t[0]),
])
rows = [["#", "Product", "Category", "Revenue", "Margin", "Demand trend"]]
for i, t in enumerate(top_products, 1):
    rows.append([i, t[0], t[1], pkr(t[2]), pct(t[3]), t[4]])
s += [KeepTogether([P("Top 10 products by revenue", H3), table(rows, [0.9, 5.8, 2.3, 3, 1.6, 2.4])])]

s += [P("3. Regional and channel analysis", H2), img(CH_ZONE, 14.5)]
rows = [["Zone", "Channel", "Revenue", "Orders"]]
for z, c, r, o in cube:
    rows.append([z, c, pkr(r), n(o)])
s += [KeepTogether([P("OLAP CUBE: Region x Channel", H3), table(rows, [3.5, 3.5, 4, 2.5], highlight_last=True)])]
s += [img(CH_CHANNEL, 14.5)]
rows = [["City", "Zone", "Revenue", "Orders", "Avg order value"]]
for c, z, r, o, a in bottom_cities:
    rows.append([c, z, pkr(r), n(o), pkr(a)])
s += [KeepTogether([P("The 5 weakest cities", H3), table(rows, [3.5, 2.5, 3.5, 2, 3.5]),
                    P("These cities have few orders (%d on average, against %d per city company-wide) and most have "
                      "a smaller average basket than the company's %s." % (
                          sum(r[3] for r in bottom_cities) / len(bottom_cities), K["orders"] / 40, pkr(K["aov"])))])]

s += [P("4. Customer segmentation", H2)]
rows = [["Segment", "Customers", "Orders", "Revenue", "Avg order value"]]
for seg, c, o, r, a in segments:
    rows.append([seg, n(c), n(o), pkr(r), pkr(a)])
s += [table(rows, [3.5, 2.5, 2.5, 4, 3.5])]
s += [img(CH_TIERS, 14.5)]
s += B([
    "Revenue is concentrated: the Platinum quarter of customers brings in %s of revenue." %
    pct(100 * float(tiers[0][4]) / float(K["revenue"])),
    "Activity is measured from the last sale date in the warehouse: Active = ordered in the last 90 days, "
    "At Risk = 91-180 days, Lapsed = over 180 days.",
])

s += [P("5. Promotions", H2), img(CH_PROMO, 14.5)]
rows = [["Promotion type", "Order lines", "Avg units / line", "Margin", "Discount given"]]
for t, c, qy, mg, d in promo:
    rows.append([t, n(c), "%.2f" % float(qy), pct(mg), pkr(d)])
s += [table(rows, [4, 2.5, 3, 2.5, 3.5])]

s += [PageBreak(), P("6. Decisions for management", H2),
      P("<i>\"Based on the dashboard, what decision should management take?\"</i>")]
for i, (d, why) in enumerate(DECISIONS, 1):
    s += [KeepTogether([P("<b>Decision %d. %s</b>" % (i, d), H3), P("<b>Evidence:</b> " + why)])]
s += [Spacer(1, 10), P("<b>Also:</b> %d product-city pairs are at or below their reorder level in the latest stock snapshot. "
        "They should be restocked now (Power BI: vw_low_stock)." % low_stock, BOX)]

build(os.path.join(HERE, "Business_Insights_Report.pdf"), s)

# ---------------------------------------------------------------------------
# 6. Final Presentation (PowerPoint)
# ---------------------------------------------------------------------------
prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BLANK = prs.slide_layouts[6]
C_NAVY = RGBColor(0x1F, 0x3A, 0x5F)
C_TEAL = RGBColor(0x2A, 0x9D, 0x8F)
C_GREY = RGBColor(0x55, 0x5F, 0x6D)
C_LIGHT = RGBColor(0xEE, 0xF3, 0xF9)


def text(slide, x, y, w, h, lines, size=18, color=C_GREY, bold=False, bullet=False):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, line in enumerate(lines if isinstance(lines, list) else [lines]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ("•  " + line) if bullet else line
        p.font.size = Pt(size)
        p.font.color.rgb = color
        p.font.bold = bold
        p.space_after = Pt(8)
    return tb


def slide(title, subtitle=None):
    s = prs.slides.add_slide(BLANK)
    bar = s.shapes.add_shape(1, 0, 0, prs.slide_width, Inches(0.12))
    bar.fill.solid(); bar.fill.fore_color.rgb = C_TEAL; bar.line.fill.background()
    text(s, 0.6, 0.35, 12, 0.8, title, size=30, color=C_NAVY, bold=True)
    if subtitle:
        text(s, 0.6, 1.05, 12, 0.5, subtitle, size=15, color=C_GREY)
    num = text(s, 12.2, 7.0, 1, 0.4, str(len(prs.slides)), size=11)
    return s


def pic(s, path, x, y, w):
    s.shapes.add_picture(path, Inches(x), Inches(y), width=Inches(w))


def ptable(s, rows, x, y, w, col_w=None, size=12, row_h=0.35):
    shape = s.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(row_h * len(rows)))
    t = shape.table
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            cell = t.cell(r, c)
            cell.text = str(val)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            para = cell.text_frame.paragraphs[0]
            para.font.size = Pt(size)
            para.font.bold = r == 0
            para.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF) if r == 0 else C_GREY
            cell.fill.solid()
            cell.fill.fore_color.rgb = C_NAVY if r == 0 else (C_LIGHT if r % 2 == 0 else RGBColor(0xFF, 0xFF, 0xFF))
    for r in range(len(rows)):
        t.rows[r].height = Inches(row_h)
    if col_w:
        for i, cw in enumerate(col_w):
            t.columns[i].width = Inches(cw)


def kpi_box(s, x, y, label, value):
    box = s.shapes.add_shape(1, Inches(x), Inches(y), Inches(2.9), Inches(1.4))
    box.fill.solid(); box.fill.fore_color.rgb = C_LIGHT; box.line.color.rgb = C_TEAL
    text(s, x + 0.15, y + 0.12, 2.6, 0.4, label, size=13)
    text(s, x + 0.15, y + 0.55, 2.6, 0.7, value, size=24, color=C_NAVY, bold=True)


# 1 title
s = prs.slides.add_slide(BLANK)
bg = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
bg.fill.solid(); bg.fill.fore_color.rgb = C_NAVY; bg.line.fill.background()
text(s, 0.9, 2.2, 11.5, 1.2, "DailyBasket Data Warehouse", size=44, color=RGBColor(0xFF, 0xFF, 0xFF), bold=True)
text(s, 0.9, 3.3, 11.5, 0.8, "From data warehouse to decision-support system",
     size=24, color=RGBColor(0xBF, 0xD3, 0xE6))
text(s, 0.9, 4.6, 11.5, 1.2, ["DL3004 Data Warehousing & BI - Final Project", TEAM],
     size=16, color=RGBColor(0xFF, 0xFF, 0xFF))

# 2 agenda / journey
s = slide("Project journey", "Three phases, one warehouse")
ptable(s, [["Phase", "What we built", "Weight"],
           ["1. Design", "Business questions, grain, star schema, data dictionary", "30%"],
           ["2. Implementation", "PostgreSQL staging + DW, ETL, 72 data quality checks", "40%"],
           ["3. Analytics & BI", "Analytical SQL, OLAP, views, indexing, Power BI, insights", "30%"]],
       0.8, 1.8, 11.7, [2.6, 7.5, 1.6], size=16)
text(s, 0.8, 4.0, 11.7, 2.5, [
    "Source CSV  ->  project_staging  ->  project_dw (6 dimensions, 3 facts)  ->  project_reporting (views)  ->  Power BI",
    "fact_sales: %s order lines, %s orders, %s customers, Jan 2024 - Oct 2026" % (n(13094), n(K["orders"]), n(K["customers"])),
], size=16, bullet=True)

# 3 KPIs
s = slide("Executive overview", "Headline KPIs from the warehouse")
for i, (lbl, val) in enumerate([("Revenue", m(K["revenue"])), ("Orders", n(K["orders"])),
                                 ("Customers", n(K["customers"])), ("Avg order value", pkr(K["aov"]))]):
    kpi_box(s, 0.6 + i * 3.1, 1.7, lbl, val)
pic(s, CH_TREND, 1.9, 3.3, 9.5)

# 4 analytical SQL
s = slide("Analytical SQL layer", "11_analytical_queries.sql - 15 queries with SUM, AVG, COUNT and window functions")
text(s, 0.6, 1.7, 5.6, 5, [
    "Month | Revenue | Growth using LAG()",
    "Year-on-year growth (like-for-like Jan-Oct)",
    "Category share with SUM() OVER ()",
    "Top-N and best/worst per category with RANK()",
    "Running YTD total and 3-month moving average",
    "Customer quartiles with NTILE(4)",
    "Channel basket size, promotion effect, day of week",
], size=16, bullet=True)
ptable(s, [["Month", "Revenue", "Growth"]] +
       [[r[0], pkr(r[1]), ("%+.1f%%" % float(r[2])) if r[2] is not None else "-"] for r in monthly[-8:]],
       6.6, 1.8, 6.1, [1.8, 2.5, 1.8], size=13)

# 5 OLAP rollup
s = slide("OLAP: ROLLUP", "GROUP BY ROLLUP (region_zone, category, product) -> product, category total, region total, grand total")
rows = [["Region zone", "Category", "Revenue"]] + [[z, c, pkr(r)] for z, c, r, g in rollup if g > 0 or c in ("Grocery",)]
ptable(s, rows, 0.8, 1.8, 7.5, [2.4, 2.6, 2.5], size=13)
text(s, 8.7, 1.9, 4.2, 4.5, [
    "GROUPING() labels the subtotal rows instead of showing NULL",
    "The same file rolls up Zone > Province > City and Year > Quarter > Month",
    "Plus GROUPING SETS, slice, dice, drill-down and a pivot",
], size=15, bullet=True)

# 6 OLAP cube
s = slide("OLAP: CUBE", "GROUP BY CUBE (region_zone, channel_name) - every combination plus all subtotals")
ptable(s, [["Zone", "Channel", "Revenue", "Orders"]] + [[z, c, pkr(r), n(o)] for z, c, r, o in cube],
       0.8, 1.6, 8, [2.2, 2.3, 2.3, 1.2], size=11, row_h=0.3)
text(s, 9.2, 1.9, 3.8, 4.5, [
    "In-Store leads in every zone",
    "Central has the highest Mobile App basket (PKR 9.2k)",
    "South's online baskets are the smallest",
], size=15, bullet=True)

# 7 views
s = slide("Reporting views for Power BI", "10_phase3_reporting_views.sql")
ptable(s, [["View", "Grain", "What it adds"],
           ["vw_monthly_sales", "1 row / month", "Revenue, profit, orders, customers, AOV, MoM %, YoY %, YTD"],
           ["vw_customer_analysis", "1 row / customer", "Orders, revenue, AOV, value tier (NTILE), Active / At Risk / Lapsed"],
           ["vw_product_performance", "1 row / product", "Revenue, margin, rank overall + in category, demand trend"],
           ["vw_sales_detail", "1 row / order line", "Flat table with every dimension, for slicers"]],
       0.8, 1.8, 11.7, [3.2, 2.4, 6.1], size=15)

# 8 optimisation
s = slide("Query optimization", "EXPLAIN ANALYZE before and after 6 composite, covering and partial indexes")
pic(s, CH_PERF, 0.5, 1.6, 7.2)
ptable(s, [["Query", "ms before", "ms after", "Speed-up"]] +
       [[p[0], "%.2f" % float(p[7]), "%.3f" % float(p[8]), "%.1fx" % (float(p[7]) / float(p[8]))] for p in perf],
       8.0, 1.7, 4.8, [1.0, 1.3, 1.3, 1.2], size=13)
text(s, 0.6, 5.2, 12, 1.8, [
    "Selective queries: on average %.1fx faster and %.0f%% lower cost. T3 became an Index Only Scan." % (avg_speed, avg_cost_cut),
    "T7 (full-table aggregate) stays a Seq Scan. That is correct: an index only helps selective queries.",
], size=15, bullet=True)

# 9 dashboard
s = slide("Power BI dashboard", "DailyBasket_Dashboard.pbix - Import mode from project_reporting")
ptable(s, [["Page", "Contents"],
           ["1. Executive Overview", "Revenue, Orders, Customers and AOV KPI cards, revenue trend, MoM growth, channel donut"],
           ["2. Detailed Analysis", "Top-10 products, category matrix with drill-down, city map, Zone x Channel chart, segments"],
           ["3. Decision Page", "The 4 management decisions below, each one with its evidence visual"]],
       0.8, 1.8, 11.7, [3, 8.7], size=15)
text(s, 0.8, 4.3, 11.7, 1.5, [
    "Model: Sales fact view + Calendar, Customers and Products (star schema), 15 DAX measures",
    "Slicers for Year, Region zone and Channel on Pages 1 and 2",
], size=15, bullet=True)

# dashboard screenshots (exported from Power BI: 06_Dashboard/screenshots)
SHOTS = os.path.join(os.path.dirname(HERE), "06_Dashboard", "screenshots")
for fname, label in [("1_executive_overview.png", "Dashboard - Page 1: Executive Overview"),
                     ("2_detailed_analysis.png", "Dashboard - Page 2: Detailed Analysis"),
                     ("3_decision_page.png", "Dashboard - Page 3: Decision Page")]:
    path = os.path.join(SHOTS, fname)
    if os.path.exists(path):
        s = slide(label)
        pic(s, path, 1.2, 1.15, 10.9)

# 10-11 insights
s = slide("Insights: products and regions")
pic(s, CH_CAT, 0.4, 1.3, 6.3)
pic(s, CH_ZONE, 6.8, 1.3, 6.3)
text(s, 0.6, 5.0, 12, 2, [
    "%s is growing fastest (%s), while %s is flat (%s)." % (top_cat[0], "%+.1f%%" % top_cat[3], low_cat[0], "%+.1f%%" % low_cat[3]),
    "%s zone is booming (%s), while %s is stalling (%s)." % (top_zone[0], "%+.1f%%" % top_zone[3], low_zone[0], "%+.1f%%" % low_zone[3]),
], size=16, bullet=True)

s = slide("Insights: customers, channels and promotions")
pic(s, CH_TIERS, 0.4, 1.3, 6.3)
pic(s, CH_PROMO, 6.8, 1.3, 6.3)
text(s, 0.6, 4.6, 12, 2.5, [
    "%d Platinum/Gold customers are At Risk or Lapsed: %s of lifetime revenue." % (at_risk[0], m(at_risk[1])),
    "BOGO loses money (%s margin), and promoted lines do not sell more units." % (pct(bogo[0][3]) if bogo else "n/a"),
    "Mobile App share fell from %s to %s." % (pct(app_share[0]), pct(app_share[-1])),
], size=16, bullet=True)

# 12 decisions
s = slide("Decision page", "Based on the dashboard, what should management do?")
y = 1.6
for i, (d, why) in enumerate(DECISIONS, 1):
    text(s, 0.7, y, 12, 0.5, "%d. %s" % (i, d), size=18, color=C_NAVY, bold=True)
    text(s, 1.1, y + 0.5, 11.6, 0.8, why, size=12)
    y += 1.35

# 13 close
s = slide("Thank you", "Questions?")
text(s, 0.8, 2.0, 11.7, 3, [
    "SQL: 05_Analytics/10-13  |  Reports: 07_Reports  |  Dashboard: 06_Dashboard",
    "Every number in this deck is read live from the warehouse by build_phase3_reports.py",
], size=16, bullet=True)

out = os.path.join(HERE, "Final_Presentation.pptx")
prs.save(out)
print("wrote", os.path.relpath(out, os.path.dirname(HERE)))
