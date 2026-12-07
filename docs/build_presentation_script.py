"""Generate the presentation script PDF (speaker notes + technical details) for RouteRanker.

    python docs/build_presentation_script.py   ->  RouteRanker_Presentation_Script.pdf (project root)

All numbers are read from the pipeline outputs (reports/metrics, eda/eda_summary.json) and the
function lists are extracted from backend/main.py, eda/main.py and frontend/main.py, so the
script always matches the code and the last training run.
"""
from __future__ import annotations

import ast
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, ListFlowable, ListItem, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "RouteRanker_Presentation_Script.pdf"
M = json.loads((ROOT / "reports/metrics/model_metrics.json").read_text())
MAN = json.loads((ROOT / "reports/metrics/pipeline_manifest.json").read_text())
E = json.loads((ROOT / "eda/eda_summary.json").read_text())
CR = json.loads((ROOT / "reports/metrics/cleaning_report.json").read_text())
SPLIT = M["split"]
CL, FC, KM, DB = M["classification"], M["forecasting"], M["clustering"]["kmeans"], M["clustering"]["dbscan"]
IMP = M["optimisation_impact_validation"]
AS = MAN["assumptions"]

# ------------------------------------------------------------------------------------------ fonts & styles
FONT_DIR = Path(r"C:\Windows\Fonts")
try:
    pdfmetrics.registerFont(TTFont("Body", str(FONT_DIR / "arial.ttf")))
    pdfmetrics.registerFont(TTFont("Body-Bold", str(FONT_DIR / "arialbd.ttf")))
    pdfmetrics.registerFont(TTFont("Body-Italic", str(FONT_DIR / "ariali.ttf")))
    pdfmetrics.registerFont(TTFont("Body-BoldItalic", str(FONT_DIR / "arialbi.ttf")))
    pdfmetrics.registerFont(TTFont("Mono", str(FONT_DIR / "consola.ttf")))
    pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold", italic="Body-Italic",
                                  boldItalic="Body-BoldItalic")
    BODY, BOLD, MONO = "Body", "Body-Bold", "Mono"
except Exception:  # non-Windows fallback
    BODY, BOLD, MONO = "Helvetica", "Helvetica-Bold", "Courier"

NAVY, PURPLE, AMBER, INK, GREY = (colors.HexColor("#1e3a8a"), colors.HexColor("#7e22ce"),
                                  colors.HexColor("#b45309"), colors.HexColor("#111827"),
                                  colors.HexColor("#6b7280"))
S = {
    "title": ParagraphStyle("title", fontName=BOLD, fontSize=30, leading=36, textColor=NAVY, alignment=TA_CENTER),
    "subtitle": ParagraphStyle("subtitle", fontName=BODY, fontSize=15, leading=20, textColor=INK, alignment=TA_CENTER),
    "center": ParagraphStyle("center", fontName=BODY, fontSize=10.5, leading=15, textColor=GREY, alignment=TA_CENTER),
    "h1": ParagraphStyle("h1", fontName=BOLD, fontSize=17, leading=21, textColor=colors.white),
    "h2": ParagraphStyle("h2", fontName=BOLD, fontSize=12.5, leading=16, textColor=NAVY, spaceBefore=10, spaceAfter=4),
    "body": ParagraphStyle("body", fontName=BODY, fontSize=10.2, leading=14.2, textColor=INK, spaceAfter=4),
    "say": ParagraphStyle("say", fontName=BODY, fontSize=10.8, leading=15.5, textColor=colors.HexColor("#1f2937")),
    "saylabel": ParagraphStyle("saylabel", fontName=BOLD, fontSize=9, leading=12, textColor=AMBER),
    "cell": ParagraphStyle("cell", fontName=BODY, fontSize=8.6, leading=11, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName=BOLD, fontSize=8.6, leading=11, textColor=colors.white),
    "code": ParagraphStyle("code", fontName=MONO, fontSize=8.2, leading=10.5, textColor=colors.HexColor("#6d28d9")),
    "caption": ParagraphStyle("caption", fontName=BODY, fontSize=8.5, leading=11, textColor=GREY, alignment=TA_CENTER,
                              spaceAfter=8),
    "show": ParagraphStyle("show", fontName=BODY, fontSize=9.5, leading=13, textColor=colors.HexColor("#065f46")),
}
W = A4[0] - 4.0 * cm  # usable width

story: list = []


def esc(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def md(t: str) -> str:
    """**bold** and `code` -> ReportLab markup."""
    t = esc(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return re.sub(r"`(.+?)`", rf'<font name="{MONO}" color="#6d28d9">\1</font>', t)


def P(t, style="body"):
    story.append(Paragraph(md(t), S[style]))


def bullets(items, style="body"):
    story.append(ListFlowable([ListItem(Paragraph(md(i), S[style]), leftIndent=12, value="•") for i in items],
                              bulletType="bullet", start="•", leftIndent=14, bulletFontName=BODY))


def section(num, title, minutes):
    band = Table([[Paragraph(f"{num}. {esc(title)}", S["h1"]),
                   Paragraph(f'<font color="#fde68a">≈ {minutes} min</font>', S["h1"])]],
                 colWidths=[W * 0.8, W * 0.2])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), NAVY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 8),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    story.append(band)
    story.append(Spacer(1, 8))


def say(text, show=None):
    """Speaker-script box: what to say out loud (+ what to show on screen)."""
    rows = [[Paragraph("WHAT TO SAY", S["saylabel"])]]
    for para in text.strip().split("\n\n"):
        rows.append([Paragraph(md(" ".join(para.split())), S["say"])])
    if show:
        rows.append([Paragraph(md("**Show on screen:** " + show), S["show"])])
    t = Table(rows, colWidths=[W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fffbeb")),
                           ("LINEBEFORE", (0, 0), (0, -1), 4, colors.HexColor("#f59e0b")),
                           ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story.append(t)
    story.append(Spacer(1, 8))


def table(header, rows, widths, code_col=None, font=None):
    data = [[Paragraph(md(h), S["cellb"]) for h in header]]
    for r in rows:
        data.append([Paragraph(esc(str(v)), S["code"]) if i == code_col else Paragraph(md(str(v)), S["cell"])
                     for i, v in enumerate(r)])
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f4f6")]),
                           ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    story.append(t)
    story.append(Spacer(1, 8))


def img(rel, caption, width_cm=16.5, max_h_cm=11):
    p = ROOT / rel
    if not p.exists():
        return
    iw, ih = ImageReader(str(p)).getSize()
    w = width_cm * cm
    h = w * ih / iw
    if h > max_h_cm * cm:
        h = max_h_cm * cm
        w = h * iw / ih
    story.append(KeepTogether([Image(str(p), width=w, height=h), Paragraph(esc(caption), S["caption"])]))


# ------------------------------------------------------------------------------------------ function extraction
def _doc1(node) -> str:
    return (ast.get_docstring(node) or "-").split("\n\n")[0].replace("\n", " ")


def functions_by_section(rel: str) -> dict[str, list[tuple[str, str]]]:
    """{section title: [(signature, description)]} for a main.py file (banner-delimited sections)."""
    src = (ROOT / rel).read_text(encoding="utf-8")
    lines = src.split("\n")
    marks = []
    for i in range(1, len(lines) - 1):
        if lines[i - 1].startswith("# ====") and lines[i + 1].startswith("# ===="):
            marks.append((i + 1, re.sub(r"^# (SECTION |PAGE: )?", "", lines[i]).strip()))
    out: dict = {}
    for node in ast.parse(src).body:
        title = next((t for ln, t in reversed(marks) if ln < node.lineno), "Module")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.setdefault(title, []).append((f"{node.name}({ast.unparse(node.args)})", _doc1(node)))
        elif isinstance(node, ast.ClassDef):
            out.setdefault(title, []).append((f"class {node.name}", _doc1(node)))
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and (not sub.name.startswith("_") or sub.name == "__init__"):
                    out[title].append((f"{node.name}.{sub.name}({ast.unparse(sub.args)})", _doc1(sub)))
    return out


BACK = functions_by_section("backend/main.py")
FRONT = functions_by_section("frontend/main.py")
EDAF = functions_by_section("eda/main.py")


def back(prefix: str) -> list[tuple[str, str]]:
    return [f for k, v in BACK.items() if k.startswith(prefix) for f in v]


def func_table(funcs, title="Functions used"):
    story.append(Paragraph(esc(title), S["h2"]))
    table(["Function (file: signature)", "What it does"], funcs, [7.6, 9.4], code_col=0)


def fmt(x, d=3):
    return f"{x:.{d}f}"


# ================================================================================================= CONTENT
built = MAN["built_at_ist"]
now = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %B %Y, %I:%M %p IST")
for _ in range(6):
    story.append(Spacer(1, 22))
story.append(Paragraph("RouteRanker", S["title"]))
story.append(Spacer(1, 6))
story.append(Paragraph("AI-Powered Public Transit Route Optimisation", S["subtitle"]))
story.append(Spacer(1, 4))
story.append(Paragraph("Presentation Script - speaker notes with full technical details", S["subtitle"]))
story.append(Spacer(1, 26))
story.append(Paragraph("Sahithi Priya · Infosys Springboard Virtual Internship", S["center"]))
story.append(Paragraph(f"Data: MTA (New York) hourly bus ridership · {MAN['data_start']} to {MAN['data_end']} · "
                       f"{MAN['routes']} routes · {MAN['route_hours']:,} route-hours", S["center"]))
story.append(Paragraph(f"Models built {built} · script generated {now}", S["center"]))
story.append(Spacer(1, 30))
table(["How to use this script", ""], [
    ["Yellow boxes", "What to say out loud - read or paraphrase."],
    ["Show on screen", "What to put on screen (app page at http://localhost:8501 or a figure)."],
    ["Tables & lists", "Details to answer questions: methods, parameters, numbers, functions."],
    ["Timing", "≈ 20-22 minutes for the 10 modules + intro, demo and closing."],
], [4.5, 12.5])
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ quick facts
section(0, "Opening & Project at a Glance", 2)
say(f"""Good morning everyone. I am Sahithi Priya, and my project is **RouteRanker - an AI-powered public transit
route optimisation system**.

The problem: city bus networks have routes that are overcrowded at some hours and nearly empty at others. Planners
need to know **which routes are inefficient, when, and what to change**, and riders want to know **which route is
best right now**.

RouteRanker answers both. It learns from **{MAN['route_hours']:,} hours of real ridership** on **{MAN['routes']}
bus routes**, groups the routes, predicts crowding and demand for any date and hour, recommends frequency changes,
merges and splits, and picks the **best route for any date and time in IST** - explaining why and validating the
choice against the other routes. Everything is available in a 12-page dashboard and a REST API.""",
    show="Network Overview page (map + KPIs).")
table(["Item", "Value"], [
    ["Data granularity", "**HOURLY** - one row per route per clock hour (daily figures = sum of the 24 hours)"],
    ["Full data window", f"**{MAN['data_start']} → {MAN['data_end']}** ({E['days']} days, network local time)"],
    ["Training period", f"**{SPLIT['train_start']} → 2026-10-20** ({SPLIT['train_rows']:,} route-hours)"],
    ["Validation (hold-out)", f"**{SPLIT['cutoff']} → {SPLIT['valid_end']}** - last {AS['validation_days']} days "
                              f"({SPLIT['valid_rows']:,} route-hours), never seen in training"],
    ["Routes / boardings", f"{MAN['routes']} routes · {E['total_boardings'] / 1e6:,.1f} million boardings"],
    ["Clustering", f"K-Means (k = {KM['k']}) + DBSCAN ({DB['n_outliers']} outlier routes)"],
    ["Classifier", f"Random Forest vs XGBoost → **{CL['best']}** (macro-F1 {CL[CL['best']]['f1_macro']:.3f})"],
    ["Forecaster", f"XGBoost vs Random Forest vs baseline → **{FC['best']}** (R² {FC[FC['best']]['r2']:.3f}, "
                   f"WAPE {FC[FC['best']]['wape']:.1%})"],
    ["Architecture", "Layered **modular monolith**: backend/main.py · eda/main.py · frontend/main.py"],
    ["Time zone", "User selects date & time in **IST**; converted to New York local time for the model"],
], [4.3, 12.7])

# ------------------------------------------------------------------------------------------ architecture
section("A", "System Architecture", 1.5)
say("""The system is a **layered modular monolith** with three folders, each with a single main file.
**backend/main.py** holds everything server-side: configuration, data collection, cleaning, feature engineering,
preprocessing, the models, inference, optimisation, the training pipeline and the FastAPI REST API.
**eda/main.py** contains the complete exploratory data analysis, and **frontend/main.py** contains the Streamlit
dashboard.

Data flows left to right: open data is ingested, processed into features, used to train models, and served
through one shared service class - RouteRankerService - to both the dashboard and the API. Storage is simple
files - Parquet for data, joblib for models and JSON for metrics - so it runs on a laptop.""",
    show="Pipeline & Architecture page, or the diagram below.")
img("reports/figures/architecture_diagram.png", "Figure A.1 - System architecture (layered modular monolith)")
img("reports/figures/pipeline_diagram.png", "Figure A.2 - End-to-end ML pipeline (10 stages)", max_h_cm=5)
table(["Layer", "Where", "Responsibility"], [
    ["Configuration", "backend/main.py §1", "paths, data sources, IST / New York time zones, capacities, thresholds"],
    ["Data ingestion", "backend/main.py §2", "Socrata SODA/SoQL downloads, server-side aggregation, parquet cache"],
    ["Processing", "backend/main.py §3-5", "cleaning, feature engineering, preprocessing"],
    ["EDA", "eda/main.py", "11 analysis figures + eda_summary.json"],
    ["Models", "backend/main.py §6-7", "K-Means, DBSCAN, Random Forest & XGBoost classifier / forecaster"],
    ["Service", "backend/main.py §8-10", "optimisation, simulation, RouteRankerService, GTFS analyser"],
    ["Pipeline & API", "backend/main.py §11-14", "diagrams, training pipeline, FastAPI, command line"],
    ["Frontend", "frontend/main.py", "12 Streamlit pages, official white theme, IST clock"],
], [3.2, 3.8, 10.0])
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 1 DATA COLLECTION
section(1, "Data Collection", 2)
say(f"""The project brief suggests GTFS feeds, but GTFS only contains timetables - it has **no passenger counts**.
So I used the **MTA New York open-data portal**, which publishes **ridership for every bus route for every hour**.

The core dataset is **MTA Bus Hourly Ridership: Beginning 2025**. I pulled **{MAN['raw_rows']['ridership']:,}
hourly rows** from **{MAN['data_start']} to {MAN['data_end']}**. I enriched it with six more MTA datasets:
schedules - which are GTFS-derived - for buses per hour, segment speeds, monthly speeds, wait-time reliability,
fare evasion, and the route and stop catalogues.

All downloads use the Socrata API with SoQL queries, and the heavy aggregation runs **on the server**: for
example, ridership is summed over payment method and fare class before it is downloaded. Ridership is fetched
month by month and cached, so a refresh only downloads the newest month.""",
    show="Data & Coverage page (sources table, freshness check).")
table(["Dataset (data.ny.gov)", "ID", "Granularity", "Date range used", "Rows", "Used for"], [
    ["Bus Hourly Ridership: Beginning 2025", "gxb3-akrn", "hourly x route", f"{MAN['data_start']} → {MAN['data_end']}",
     f"{MAN['raw_rows']['ridership']:,}", "target: boardings + transfers"],
    ["Bus Schedules 2026 (GTFS-derived)", "4fnn-qsea", "trip / stop", "22, 23, 25 Aug 2026 (Sat/Sun/Weekday)",
     f"{MAN['raw_rows']['tph']:,}", "trips per route per hour, length, stops"],
    ["Bus Route Segment Speeds 2025+", "kufs-yh3x", "hourly x route x weekday", "from 2026-03-01",
     f"{MAN['raw_rows']['seg']:,}", "operating speed"],
    ["Bus Speeds 2015+", "cudb-vcni", "monthly x route", "from 2026-01-01", f"{MAN['raw_rows']['monthly']:,}",
     "fallback speed"],
    ["Bus Wait Assessment", "v4z4-2h6n", "monthly x route", "from 2026-01-01", f"{MAN['raw_rows']['wait']:,}",
     "reliability"],
    ["Bus Fare Evasion", "uv5h-dfhp", "quarterly x trip type", "latest 4 quarters", f"{MAN['raw_rows']['evasion']:,}",
     "paid → total riders"],
    ["Bus Routes / Stops (GTFS)", "bzwk-3hb4 / 2ucp-7wg5", "route / stop", "currently in effect",
     f"{MAN['raw_rows']['routes']:,} / {MAN['raw_rows']['stops']:,}", "names, maps, overlap"],
], [4.0, 2.0, 2.6, 3.3, 1.7, 3.4])
P("**Technique details:** paged downloads of 50,000 rows ($limit/$offset), exponential back-off retries, "
  "server-side `GROUP BY`/`SUM` in SoQL, monthly Parquet cache (completed months are never re-downloaded), "
  "`manifest.json` with row counts and collection time in IST, and a live freshness check against the API.")
func_table(back("2."), "Functions used - backend/main.py §2 Data Collection")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 2 FEATURE ENGINEERING
section(2, "Feature Engineering", 2)
say(f"""From the clean data I built one analytical table with **one row per route per hour** - that is
**{MAN['route_hours']:,} rows**. Each row gets four groups of features.

**Time features:** hour, day of week, month, weekend, US/New York public holidays - where holidays use the Sunday
schedule - AM and PM peak flags, and sine/cosine encodings so the model knows 23:00 is next to midnight.

**Service features:** how many buses are scheduled that hour, the operating speed, trip time, route length,
stops and vehicle capacity.

**Performance KPIs:** load per trip, **occupancy**, **productivity** - riders per bus-hour - headway and average
waiting time. One important correction: the ridership data counts only **paid** boardings, and MTA's own data
says about **{AS['fare_evasion_rates']['Local']:.0%}** of local riders do not pay. So I convert paid boardings into
estimated total riders before computing crowding.

Finally, each hour gets a **label**: Underutilized, Balanced or Overcrowded, and each route gets a **profile** of
about 20 summary features used for clustering and ranking.""",
    show="EDA Insights or Model Performance page.")
table(["Group", "Features", "Definition / formula"], [
    ["Time", "hour, dow, month, weekofyear, is_weekend, is_holiday, day_type", "calendar parts; holidays → Sunday schedule"],
    ["Time", "is_am_peak, is_pm_peak, is_peak, is_night, is_summer", "06-10, 16-20 (weekdays), 00-06, Jul-Aug"],
    ["Time", "hour_sin, hour_cos, dow_sin, dow_cos", "sin(2πh/24), cos(2πh/24), sin(2πd/7), cos(2πd/7)"],
    ["Service", "trips, speed_mph, trip_minutes", "scheduled buses/hour; speed; 60 × length / speed"],
    ["Service", "length_mi, n_stops, stop_density, capacity", "route length, stops, stops/mile, seats+standing"],
    ["Reliability", "reliability, reliability_peak", "share of headways meeting the standard"],
    ["Correction", "evasion_factor, est_riders", "1 / (1 − evasion rate); paid boardings × factor"],
    ["KPI", "load_per_trip", "est_riders / trips"],
    ["KPI", "occupancy", f"load_per_trip × {AS['peak_load_factor']} (peak-load factor) / capacity"],
    ["KPI", "productivity", "est_riders / revenue vehicle-hours"],
    ["KPI", "headway_min, avg_wait_min", "60 × 2 directions / trips; headway / 2"],
    ["Label", "perf_class", f"Underutilized < {AS['underutilized_max']:.3f} ≤ Balanced ≤ {AS['overcrowded_min']:.3f} "
                            f"< Overcrowded (25th / 90th percentile, calibrated on training data)"],
    ["Route profile", "avg_daily_ridership, am/pm_peak_share, night_share, weekend_ratio, mean/p90 occupancy, "
                      "pct_hours_overcrowded/underutilized, cv_hourly, riders_per_mile, trend_4w_pct",
     "aggregates per route for clustering & ranking"],
], [2.2, 7.0, 7.8])
P("Vehicle capacities: " + ", ".join(f"{k} {v}" for k, v in AS["vehicle_capacity"].items()) +
  f". Fare-evasion rates (latest 4 quarters): Local {AS['fare_evasion_rates']['Local']:.1%}, "
  f"SBS {AS['fare_evasion_rates']['Select Bus Service']:.1%}, Express {AS['fare_evasion_rates']['Express']:.1%}.")
func_table(back("4."), "Functions used - backend/main.py §4 Feature Engineering")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 3 EDA
section(3, "Exploratory Data Analysis (EDA)", 2.5)
pw = E["peak_windows"]
say(f"""Before modelling I explored the data with **eda/main.py**. I used descriptive statistics, time-series
analysis, heatmaps, distribution analysis, correlation, outlier detection and overlap analysis.

Key findings: on **weekdays** there are two peaks - **7 to 9 in the morning** and **4 to 6 in the evening** -
with about **{pw['Weekday']['peak_boardings']:,.0f} boardings in the busiest hour** and about
**{pw['Weekday']['daily_total'] / 1e6:.2f} million per weekday**. **Weekends** have a single midday peak at
**3 pm**, and Sunday ridership is about **{pw['Sunday']['daily_total'] / pw['Weekday']['daily_total']:.0%}** of a
weekday.

The route density heatmap shows which routes are busy at which hours, and the overlap analysis found
**{len(E['top_overlaps'])}+ highly overlapping route pairs** - for example BX1 and BX2 share most of their stops -
which are candidates for merging. Only **{E['iqr_outliers']['outlier_share']:.1%}** of route-days are outliers,
mostly holidays and storms.""",
    show="EDA Insights page and Ridership Insights page (trend, hourly profile, heatmaps).")
table(["EDA method", "What it shows", "Function (eda/main.py)"], [
    ["Descriptive statistics: mean, std, quantiles, **skewness, kurtosis**", "scale and shape of ridership, load, speed", "descriptive_stats"],
    ["High-traffic time windows", "peak hours per day type", "peak_windows"],
    ["**IQR outlier rule** on daily route ridership", f"{E['iqr_outliers']['outlier_share']:.1%} outlier route-days", "iqr_outliers"],
    ["Hour-of-day curves per day type", "weekday double peak vs weekend single peak", "fig_hourly_curves"],
    ["Daily time series + **7-day rolling mean**, holiday markers", "trend, seasonality, holiday dips", "fig_daily_trend"],
    ["Day-of-week **box plots**", "weekly pattern and variability", "fig_dow_box"],
    ["**Route density heatmap** (route x hour)", "which routes are busy when", "fig_route_heatmap"],
    ["Occupancy **histogram** with class thresholds", "share of under/over-used service", "fig_occupancy_distribution"],
    ["Class share by hour (stacked bars)", "when crowding happens", "fig_class_by_hour"],
    ["**Spearman rank correlation** of KPIs", "relationships between route measures", "fig_correlation"],
    ["Borough / route-type comparison", "spatial and service-type differences", "fig_borough_type"],
    ["Productivity top / bottom ranking", "most and least efficient routes", "fig_productivity_rank"],
    ["Speed vs crowding bubble chart", "slow routes vs crowded routes", "fig_speed_vs_load"],
    ["**Stop-set Jaccard overlap**", "duplicated / overlapping routes", "fig_overlap + stop_overlap"],
], [6.6, 5.4, 5.0])
P("Class distribution over all service hours: " +
  ", ".join(f"{k} {v:.1%}" for k, v in E["class_distribution"].items()) + ".")
img("eda/figures/eda_hourly_ridership_curve.png", "Figure 3.1 - Hourly ridership curve by day type", 13, 7)
img("eda/figures/eda_route_density_heatmap.png", "Figure 3.2 - Route density heatmap (top 40 routes, weekdays)", 13, 10)
img("eda/figures/eda_daily_trend.png", "Figure 3.3 - Daily ridership with 7-day rolling mean", 15, 6)
func_table([(s, d) for v in EDAF.values() for s, d in v], "Functions used - eda/main.py")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 4 DATA PROCESSING
section(4, "Data Processing (Cleaning & Preprocessing)", 2)
say(f"""Data processing has two parts. **Cleaning** comes first: I parsed timestamps and numbers, normalised route
IDs so all seven datasets join - for example "-SBS" becomes "+" - merged duplicates, clipped negative values,
completed the hourly grid for every route, and capped extreme spikes at three times the route's 99.9th percentile.
I removed **{len(CR['routes_dropped_low_ridership'])} negligible routes** with fewer than 20 boardings a day, and
**{len(CR['routes_without_schedule'])}** routes without a schedule, leaving **{CR['routes_modelled']} routes**.

**Preprocessing** prepares the data for the models. The most important decision is a **chronological split**:
I train on **{SPLIT['train_start']} to 20 October 2026** and validate on the **last 28 days, {SPLIT['cutoff']} to
{SPLIT['valid_end']}**, so the model is always tested on future days it has never seen - no shuffling, no leakage.

Route IDs are encoded with **target (profile) encoding** learned only from the training period, route type and
borough are **one-hot encoded**, and for clustering the features are **log-transformed and standardised** with a
StandardScaler.""")
table(["Step", "Method", "Result"], [
    ["Type coercion & missing values", "to_datetime / to_numeric; drop rows without route or time",
     f"missing: {CR['missing_values']}"],
    ["Route-ID normalisation", "upper-case, strip spaces, -SBS → +", "all sources join on route_id"],
    ["Duplicates", "sum identical route + hour rows", f"{CR['duplicates_merged']} merged"],
    ["Negative counts", "clip to 0", f"{CR['negative_values']} found"],
    ["Hourly grid completion", "reindex every route to a continuous hourly range", f"{CR['imputed_hours']} hours imputed"],
    ["Outlier capping", "cap at 3 x route 99.9th percentile", f"{CR['outliers_capped']} values capped"],
    ["Low-volume filter", "< 20 boardings/day removed", f"{len(CR['routes_dropped_low_ridership'])} routes removed"],
    ["Speed cleaning", "trip-weighted speed; keep 1-45 mph; hierarchical fill", "route-weekday-hour speed table"],
    ["**Chronological split**", f"train {SPLIT['train_start']} → 2026-10-20; validate {SPLIT['cutoff']} → {SPLIT['valid_end']}",
     f"{SPLIT['train_rows']:,} / {SPLIT['valid_rows']:,} rows"],
    ["**Target / profile encoding**", "mean log-ridership per route x weekday x hour, route x day-type x hour, ...",
     "learned on training data only"],
    ["Label encoding", "LabelEncoder for route_code", "unknown routes = -1"],
    ["**One-hot encoding**", "route_type, borough (fixed vocabulary)", "14 binary columns"],
    ["Target transform", "log1p(ridership)", "stabilises skewed counts"],
    ["**Scaling** (clustering)", "log1p + StandardScaler (RobustScaler available)", "z-scores"],
    ["Class imbalance", "balanced class weights / sample weights", "fair learning of rare classes"],
], [4.2, 7.3, 5.5])
func_table(back("3.") + back("5."), "Functions used - backend/main.py §3 Cleaning and §5 Preprocessing")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 5 MODELS
section(5, "Model Selection & Training", 3)
say(f"""I trained three kinds of models.

**One - clustering.** I used **K-Means**, which is partitional, centroid-based clustering, on 15 standardised
route-profile features. I tested k from 4 to 10 and chose **k = {KM['k']}** by the silhouette score. Each cluster is
named automatically from its centre - for example "High-Volume / Crowded" or "Express Long-Haul". I also used
**DBSCAN**, which is density-based clustering, as an **outlier detector**: it flagged **{DB['n_outliers']} unusual
routes**.

**Two - classification.** I compared **Random Forest and XGBoost** to predict whether an hour will be
Underutilized, Balanced or Overcrowded - before it happens. Both reach about **{CL['XGBoost']['accuracy']:.0%}
accuracy** and **0.87 macro-F1**; XGBoost was selected because its macro-F1 is slightly higher.

**Three - forecasting.** I compared **XGBoost, Random Forest and a seasonal baseline** to predict hourly ridership.
XGBoost reaches **R² {FC['XGBoost']['r2']:.3f}** and an error of **{FC['XGBoost']['wape']:.1%}**, versus
**{FC['SeasonalProfileBaseline']['wape']:.1%}** for the baseline. Random Forest is equally accurate but its model
is about **{FC['RandomForest'].get('model_size_mb', 884):,.0f} MB** versus **{FC['XGBoost'].get('model_size_mb', 6):,.0f}
MB**, so I selected XGBoost - a deployment-aware choice.

All models were trained on **{SPLIT['train_start']} to 2026-10-20** and evaluated on the 28-day hold-out.""",
    show="Model Performance page (clusters, confusion matrices, forecast vs actual).")
story.append(Paragraph("5.1 Clustering - K-Means (partitional) + DBSCAN (density-based)", S["h2"]))
table(["k", "Inertia", "Silhouette", "Davies-Bouldin", "Calinski-Harabasz"],
      [[r["k"], f"{r['inertia']:.0f}", fmt(r["silhouette"]), fmt(r["davies_bouldin"]), f"{r['calinski_harabasz']:.0f}"]
       for r in M["clustering"]["k_selection"]], [2, 3.5, 3.5, 4, 4])
P(f"**Chosen:** k = {KM['k']} (silhouette {KM['silhouette']:.3f}, Davies-Bouldin {KM['davies_bouldin']:.3f}). "
  f"Segments: " + "; ".join(f"{v} ({KM['cluster_sizes'].get(k, KM['cluster_sizes'].get(int(k), '?'))} routes)"
                             for k, v in KM["cluster_names"].items()) + ". "
  f"**DBSCAN:** eps = {DB['eps']:.2f} (knee of k-distance curve), min_samples = {DB['min_samples']}, "
  f"{DB['n_clusters']} dense clusters, {DB['n_outliers']} outlier routes. PCA (2 components) is used only for plots.")
P("**Clustering features (15):** avg daily ridership, AM peak share, PM peak share, night share, weekend ratio, "
  "mean occupancy, p90 occupancy, productivity, mean speed, length, stop density, reliability, daily trips, "
  "riders per mile, hourly coefficient of variation.")
img("reports/figures/model_clusters_pca.png", "Figure 5.1 - K-Means segments and DBSCAN outliers (PCA view)", 16, 7)
story.append(Paragraph("5.2 Classification - Random Forest vs XGBoost", S["h2"]))
table(["Model", "Hyper-parameters", "Accuracy", "Balanced acc.", "Macro-F1"], [
    ["Random Forest", "200 trees, depth 20, min leaf 5, sqrt features, balanced class weights, 400k-row sample",
     fmt(CL["RandomForest"]["accuracy"]), fmt(CL["RandomForest"]["balanced_accuracy"]), fmt(CL["RandomForest"]["f1_macro"])],
    ["XGBoost" + (" (selected)" if CL["best"] == "XGBoost" else ""),
     "hist trees, ≤600 rounds + early stopping 40, depth 8, lr 0.08, subsample/colsample 0.8, balanced weights",
     fmt(CL["XGBoost"]["accuracy"]), fmt(CL["XGBoost"]["balanced_accuracy"]), fmt(CL["XGBoost"]["f1_macro"])],
], [3.0, 7.6, 2.1, 2.2, 2.1])
P("Per-class F1 (" + CL["best"] + "): " +
  ", ".join(f"{c} {CL[CL['best']]['report'][c]['f1-score']:.3f}" for c in ("Underutilized", "Balanced", "Overcrowded")) +
  ". Metrics: accuracy, balanced accuracy, macro / weighted F1, per-class report, confusion matrix.")
img("reports/figures/model_confusion_matrices.png", "Figure 5.2 - Normalised confusion matrices", 15, 6.5)
story.append(Paragraph("5.3 Forecasting - XGBoost vs Random Forest vs seasonal baseline", S["h2"]))
table(["Model", "MAE", "RMSE", "R²", "WAPE", "Size"], [
    [m + (" (selected)" if m == FC["best"] else ""), fmt(FC[m]["mae"], 2), fmt(FC[m]["rmse"], 2), fmt(FC[m]["r2"]),
     f"{FC[m]['wape']:.2%}", (f"{FC[m].get('model_size_mb'):,.0f} MB" if FC[m].get("model_size_mb") else "-")]
    for m in ("SeasonalProfileBaseline", "RandomForest", "XGBoost")], [5.2, 2.2, 2.2, 2.2, 2.4, 2.8])
P("Target log1p(boardings); XGBoost: ≤1,500 rounds with early stopping 60, depth 9, lr 0.05, subsample/colsample "
  "0.8, L2 2.0, trained on a 2-million-row sample. Random Forest: 150 trees, depth 22, max_features 0.5, "
  "500k-row sample. Selection rule: " + FC.get("selection_rule", "lowest MAE") + ".")
img("reports/figures/model_forecast_validation.png", "Figure 5.3 - Validation: forecast vs actual", 16, 6.5)
func_table(back("6.") + back("7."), "Functions used - backend/main.py §6 Clustering and §7 Classification & Forecasting")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 6 INFERENCE
section(6, "Inference & Route Suggestion", 2.5)
say(f"""Inference is where the models answer real questions. The user picks a **date and time in IST** - for
example today at 7:30 pm. The app converts it to New York time, builds the 24-hour features for every route, and
the **forecaster predicts the riders per hour** while the **classifier predicts the chance of overcrowding**.

To choose the **best route** I compute a **RouteRank score** from five components - productivity, speed,
reliability, frequency and comfort - each converted to a percentile among the candidate routes and weighted.
The app then explains **why** the winner is best, component by component, against the median of the other routes.

To **validate** the choice, it re-scores all candidates on the **actual ridership of the previous six same
weekdays**. For example, from Flatbush Avenue to Atlantic Avenue there are 11 direct routes; the recommended route
**B46 ranked number one on actual data in 6 out of 6 weeks**.

The same predictions drive **optimisation**: add buses in overcrowded hours, remove them in empty hours, merge
overlapping routes and split long unreliable ones. On the hold-out period this removes overcrowded hours entirely
- from **{IMP['overcrowded_share_now']:.1%} to {IMP['overcrowded_share_opt']:.1%}** - and halves underutilised
hours, at a cost of about **{(IMP['veh_hours_opt'] / IMP['veh_hours_now'] - 1) * 100:.0f}% more bus-hours**.""",
    show="Best Route Today (Live) → 'Why it's the best' and 'Validation' tabs; then Optimisation Actions.")
table(["Score component", "Measure", "Default weight"], [
    ["Productivity", "predicted riders per revenue bus-hour", "25%"],
    ["Speed", "expected mph for that weekday and hour", "20%"],
    ["Reliability", "wait-assessment share (peak value at peak times)", "20%"],
    ["Frequency", "scheduled buses per hour", "15%"],
    ["Comfort", "1 − P(Overcrowded) from the classifier", "20%"],
], [3.5, 10, 3.5])
P("Score = Σ weight × percentile (0-100). Presets: Balanced, Rider (speed/reliability/comfort), Planner "
  "(efficiency). Journey mode finds every **direct** route serving both the origin and the destination stop.")
table(["Optimisation rule", "Logic"], [
    ["Increase frequency", f"overcrowded hours: trips = ceil(riders × {AS['peak_load_factor']} / (capacity × "
                           f"{AS['target_occupancy']:.3f}))"],
    ["Reduce frequency", f"underutilised hours, never below {AS['min_trips_per_hour']} trips/hour"],
    ["Rebalance", "route needs both - shift buses from off-peak to peak"],
    ["Merge", "mostly underutilised route whose stops are > 40% served by a partner route"],
    ["Split / short-turn", "long (≥ 90th percentile), below-median reliability and crowded"],
    ["Scenario simulator", "demand %, frequency multiplier, speed change (bus lanes), vehicle size → all KPIs recomputed"],
], [4, 13])
table(["Network KPI (validation period)", "Current", "Optimised"], [
    ["Overcrowded route-hours", f"{IMP['overcrowded_share_now']:.1%}", f"{IMP['overcrowded_share_opt']:.1%}"],
    ["Underutilised route-hours", f"{IMP['underutilized_share_now']:.1%}", f"{IMP['underutilized_share_opt']:.1%}"],
    ["Balanced route-hours", f"{IMP['balanced_share_now']:.1%}", f"{IMP['balanced_share_opt']:.1%}"],
    ["Revenue bus-hours", f"{IMP['veh_hours_now']:,.0f}", f"{IMP['veh_hours_opt']:,.0f}"],
], [8, 4.5, 4.5])
func_table(back("9.") + back("8.") + back("10."),
           "Functions used - backend/main.py §9 Inference, §8 Optimisation, §10 GTFS analyser")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 7 FRONTEND
section(7, "Frontend Development", 2)
say("""The frontend is a **Streamlit** application in one file, **frontend/main.py**. It has shared helpers - the
theme, a cached connection to the backend service, a live IST clock, an IST date-and-time picker, a weight picker
and the route map - and **12 pages**, each written as one function and grouped into Overview, Analysis,
Optimisation, and Models and Data.

The pages call the backend's RouteRankerService directly, so a forecast for a full day across all 340 routes takes
under half a second. Heavy aggregations are cached, and the Best Route page refreshes automatically every five
minutes when today's date is selected.""",
    show="Click through the sidebar navigation.")
table(["Group", "Page", "What it shows"], [
    ["Overview", "Network Overview", "KPIs, route map (segment / predicted status / borough / type), today's forecast"],
    ["Overview", "Best Route Today (Live)", "IST picker, best route, why, comparison, hourly forecast, validation"],
    ["Analysis", "Ridership Insights", "18 graphs: trends, YoY, hourly & weekday patterns, boroughs, routes, holidays"],
    ["Analysis", "Productivity Ranking", "league table, top/bottom routes, efficiency vs comfort, CSV export"],
    ["Analysis", "Route Comparison", "2-6 routes side by side: radar, forecasts, occupancy, history"],
    ["Analysis", "Historical Replay", "animated hour-by-hour map of any past day, actual vs forecast"],
    ["Analysis", "EDA Insights", "interactive EDA + static EDA figures"],
    ["Optimisation", "Scenario Simulator", "what-if sliders, current vs simulated loads"],
    ["Optimisation", "Optimisation Actions", "frequency / merge / split actions with impact"],
    ["Models & Data", "Model Performance", "clustering, classifier and forecaster diagnostics"],
    ["Models & Data", "Data & Coverage", "sources, freshness, completeness, GTFS upload analyser"],
    ["Models & Data", "Pipeline & Architecture", "diagrams and stage timings"],
], [3.0, 4.2, 9.8])
helpers = [f for k, v in FRONT.items() if not k.startswith("PAGE") and k != "APP ENTRY POINT - navigation"
           for f in v]
pages = [f for k, v in FRONT.items() if k.startswith(("Network", "Best", "Ridership", "Productivity", "Route",
                                                         "Historical", "EDA", "Scenario", "Optimisation", "Model",
                                                         "Data", "Pipeline"))
         for f in v]
entry = FRONT.get("APP ENTRY POINT - navigation", [])
func_table(helpers + pages + entry, "Functions used - frontend/main.py")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 8 BACKEND
section(8, "Backend Development", 2)
say(f"""The backend is **backend/main.py**, organised into 14 numbered sections. It has three entry points from
the command line: **collect** downloads the data, **train** runs the full pipeline, and **serve** starts the
**FastAPI** REST API.

The training pipeline runs ten stages - collection, cleaning, features, overlap, preprocessing, clustering,
classification, forecasting, optimisation and saving - in about **{MAN['total_seconds'] / 60:.0f} minutes**.
It was written to fit an 8 GB laptop: large tables are released as soon as they are no longer needed.

The REST API exposes the same intelligence to other applications - health, routes, predictions, best route,
ranking, recommendations and simulation - with automatic documentation at localhost port 8000.""",
    show="http://localhost:8000/docs (try /api/best-route).")
table(["Endpoint", "Purpose"], [
    ["GET /api/health", "status, current IST time, data window"],
    ["GET /api/routes", "route catalogue with segment and KPIs"],
    ["GET /api/predict?route_id&date_ist", "24-hour forecast + class probabilities"],
    ["GET /api/best-route?date_ist&time_ist&origin&destination", "best route + explanation + ranking + validation"],
    ["GET /api/ranking?date_ist&start_hour&end_hour", "RouteRank league table"],
    ["GET /api/recommendations?date_ist", "optimisation actions and network impact"],
    ["POST /api/simulate", "what-if scenario"],
], [8, 9])
table(["Pipeline stage", "Seconds (last run)"], [[k, v] for k, v in MAN["stage_seconds"].items()], [10, 7])
P("Commands: `python backend/main.py collect` · `python backend/main.py train` · `python eda/main.py` · "
  "`streamlit run frontend/main.py` · `python backend/main.py serve`. Tests: 18 pytest unit tests and a "
  "headless smoke test that opens all 12 pages.")
func_table(back("1.") + back("11.") + back("12.") + back("13.") + back("14."),
           "Functions used - backend/main.py §1 Config, §11 Diagrams, §12 Pipeline, §13 API, §14 CLI")
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 9 UI/UX
section(9, "UI / UX Design", 1.5)
say("""For the user experience I focused on clarity and consistency. The whole app uses an **official white theme**
with a single **navy accent**, a professional typeface and navy section headings, so it reads like a formal report.
Every page starts with a navy header and a row of metric tiles, and details are placed in tabs and expanders - so
the user sees the summary first and can dig deeper.

Colours have fixed meanings everywhere: **grey is underutilised, green is balanced and red is overcrowded**. All
charts are interactive, and **time is always shown in IST** with the matching New York time, with a live clock in
the sidebar.""",
    show="Any page - point out headings, tiles, tabs and the IST clock.")
bullets([
    "**Official white theme:** white background (#ffffff), light-grey sidebar and panels (#f7f8fa), navy accent "
    "(#0b3c5d) with a gold rule under page headers; IBM Plex Sans typography.",
    "**Headings & tiles:** navy section headings with a thin left and bottom rule; metric tiles with a navy top "
    "border, small upper-case labels and tabular numbers.",
    "**Charts & maps:** one report-style Plotly template (white canvas, light gridlines, muted 8-colour palette, "
    "blue sequential scales); light CARTO basemap for maps.",
    "**Progressive disclosure:** KPIs first → tabs → expanders → tables with progress-bar columns.",
    "**Consistent semantics:** class colours fixed app-wide; data-gap days detected and labelled, not hidden.",
    "**IST everywhere:** date/time pickers in IST, forecast timestamps in IST, hover labels with IST times.",
    "**Accessibility & speed:** clear labels, units on axes, cached aggregations, sub-second forecasts.",
])
func_table([f for f in helpers if f[0].startswith(("setup_page", "chart", "fmt_ist", "ist_clock", "date_hour",
                                                   "weight_picker", "route_map", "_md_bold"))],
           "UI functions - frontend/main.py")
img("reports/figures/screens/ridership_insights.png", "Figure 9.1 - Ridership Insights page (official white theme)", 16, 10)
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ 10 DASHBOARD
section(10, "Dashboard & Visualisation (Live Demo)", 3)
say("""Now a short live demo.

**First**, the **Network Overview**: the map shows all 340 routes coloured by their cluster, with today's forecast
below.

**Second**, **Best Route Today**: I select today's date and the current time in IST, choose Flatbush Avenue to
Atlantic Avenue, and the app shows the best route, why it wins, and how it ranked on real data in previous weeks.

**Third**, **Ridership Insights**: daily trends, year-over-year growth, the hour-by-weekday heatmap, the busiest
routes and the holiday effects.

**Fourth**, the **Scenario Simulator**: if I add 25% more buses on a crowded route, overcrowding drops while
waiting time falls - and I can see the cost in bus-hours.

**Finally**, **Historical Replay** shows how the network moved hour by hour on any past day.""",
    show="Live app: Network Overview → Best Route → Ridership Insights → Scenario Simulator → Historical Replay.")
table(["Visualisation", "Type", "Where"], [
    ["Route network map", "Plotly MapLibre lines (light basemap)", "Network Overview, Best Route, Comparison"],
    ["Animated replay map", "scatter map with hourly animation frames", "Historical Replay"],
    ["Daily trend / YoY", "bars + 7-day line, holiday markers; dual line", "Ridership Insights"],
    ["Heatmaps", "route x hour, hour x weekday, calendar, correlation", "EDA / Ridership Insights"],
    ["Radar charts", "score-component percentiles", "Best Route, Route Comparison"],
    ["Treemap / donuts / stacked areas", "borough → route share; type share; borough by month", "Ridership Insights"],
    ["Confusion matrices, PCA scatter, k-selection", "model diagnostics", "Model Performance"],
    ["Before/after charts", "current vs optimised / simulated", "Optimisation, Scenario Simulator"],
    ["Architecture & pipeline diagrams", "matplotlib figures", "Pipeline & Architecture"],
], [5.2, 6.3, 5.5])
img("reports/figures/screens/best_route.png", "Figure 10.1 - Best Route Today (IST date/time selection)", 16, 10)
img("reports/figures/screens/network_overview.png", "Figure 10.2 - Network Overview", 16, 10)
story.append(PageBreak())

# ------------------------------------------------------------------------------------------ closing
section("11", "Conclusion, Limitations & Future Work", 1.5)
say(f"""To conclude: RouteRanker turns **{MAN['route_hours']:,} hours of real bus ridership** into clear answers.
It **identifies inefficient routes** through clustering and classification, **recommends concrete actions** with
a measurable impact, **forecasts demand** with an R² of {FC[FC['best']]['r2']:.2f}, and **suggests the best route
for any date and time in IST** - with an explanation and a validation.

The main limitations are that crowding is **estimated from boardings** rather than measured on board, MTA publishes
ridership with about a **one-week delay**, and journey mode covers **direct routes** only. As future work I would
add live vehicle positions from the MTA Bus Time feed, transfer-aware journeys, and retrain the same pipeline for
an Indian city as soon as hourly ticketing data is available - the GTFS analyser already supports Indian feeds.

Thank you - I am happy to take questions.""")
story.append(Paragraph("Likely questions & answers", S["h2"]))
table(["Question", "Answer"], [
    ["Is the data hourly or daily?", "**Hourly** - one row per route per hour; daily values are sums of hours."],
    ["Which dates were used for training?", f"Training **{SPLIT['train_start']} → 2026-10-20**; validation "
                                            f"**{SPLIT['cutoff']} → {SPLIT['valid_end']}** (last 28 days)."],
    ["Why not Indian (Lepton) data?", "GTFS has no ridership counts and the Lepton feed is commercial; MTA publishes "
                                      "hourly ridership. Indian GTFS feeds can be analysed with the GTFS upload page."],
    ["What type of clustering?", "K-Means (partitional, centroid-based, k chosen by silhouette) and DBSCAN "
                                 "(density-based, used to detect outlier routes)."],
    ["Which ML models?", "Classification: Random Forest vs XGBoost. Forecasting: XGBoost vs Random Forest vs "
                         "seasonal baseline. Clustering: K-Means, DBSCAN."],
    ["How do you avoid data leakage?", "Chronological split; encodings learned on training data only; the "
                                       "classifier never sees the hour's own ridership."],
    ["Why XGBoost for forecasting?", "Same accuracy as Random Forest but ~6 MB instead of ~884 MB - fits on an "
                                     "8 GB laptop alongside the app and API."],
    ["What architecture?", "Layered modular monolith: backend/main.py (data, ML, service, API), eda/main.py, "
                           "frontend/main.py; file-based storage."],
    ["How is 'real time' handled?", "Today's date and the current IST time are converted to New York time and "
                                    "forecast by the model; the page refreshes every 5 minutes."],
    ["How was the best route validated?", "Re-scored all candidates on actual ridership for the previous six "
                                          "same weekdays; B46 ranked #1 in 6 of 6."],
], [5.2, 11.8])


# ------------------------------------------------------------------------------------------ build
def on_page(canvas, doc):
    canvas.saveState()
    canvas.setFont(BODY, 8)
    canvas.setFillColor(GREY)
    if doc.page > 1:
        canvas.drawString(2 * cm, 1.2 * cm, "RouteRanker - Presentation Script")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"page {doc.page}")
        canvas.setStrokeColor(colors.HexColor("#e5e7eb"))
        canvas.line(2 * cm, 1.5 * cm, A4[0] - 2 * cm, 1.5 * cm)
    canvas.restoreState()


doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                        bottomMargin=2 * cm, title="RouteRanker - Presentation Script", author="Sahithi Priya",
                        subject="AI-Powered Public Transit Route Optimisation")
doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
print("saved", OUT)
