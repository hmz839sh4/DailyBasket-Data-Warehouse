# Dashboard (Phase 3)

| File | What it is |
|---|---|
| `DailyBasket_Dashboard.pbix` | The Power BI report (Import mode from the `project_reporting` views in `dailybasket_dw`) |
| `Dashboard_Screenshots.pdf` | All 3 pages, exported from Power BI (File > Export > Export to PDF) |
| `screenshots/` | The same pages as PNG images (used in the presentation) |
| `pbip/` | The same report saved as a Power BI Project (text files: TMDL model + PBIR pages), so changes show up in git |
| `tools/patch_model.py`, `tools/build_report_pages.py` | Scripts that wrote the model measures and the 3 pages into `pbip/` |
| `POWER_BI_GUIDE.md` | How the model, measures and pages are built, step by step |

Pages: **1. Executive Overview** (Revenue, Orders, Customers, AOV and YoY KPI cards, sales trend, MoM growth, channel mix),
**2. Detailed Analysis** (top products, category drill-down matrix, Region x Channel, cities, customer segments and value tiers),
**3. Decision Page** (4 management decisions, each with the visual that proves it).

To refresh with new data: open `DailyBasket_Dashboard.pbix`, then Home > Refresh. Sign in to PostgreSQL as `postgres` if Power BI asks.
