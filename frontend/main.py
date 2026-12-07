"""RouteRanker - FRONTEND (single main file, Streamlit).

All user-interface code lives here: shared UI helpers (theme, IST clock, IST date/time
picker, scoring-weight picker, route map) and the 12 dashboard pages:

  Overview       Network Overview · Best Route Today (Live)
  Analysis       Ridership Insights · Productivity Ranking · Route Comparison · Historical Replay · EDA Insights
  Optimisation   Scenario Simulator · Optimisation Actions
  Models & Data  Model Performance · Data & Coverage · Pipeline & Architecture

The pages call the backend service layer (``backend/main.py``: RouteRankerService,
optimiser, simulator, GTFS analyser) and read EDA outputs from ``eda/``.

Usage (from the project root, after ``python backend/main.py train`` and ``python eda/main.py``):
    streamlit run frontend/main.py          # http://localhost:8501
"""
from __future__ import annotations

import json
import re
import sys
import textwrap
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import main as C  # noqa: E402  (backend module doubles as the config namespace C.*)
from backend.main import (COMPONENTS, PRESETS, RouteRankerService, analyse_gtfs, ist_to_transit,  # noqa: E402
                          latest_timestamp, now_ist, simulate_scenario)


# ====================================================================================================
# SHARED UI HELPERS
# ====================================================================================================
CLASS_COLORS = {"Underutilized": "#9aa5b1", "Balanced": "#2a7f62", "Overcrowded": "#b3261e", "No service": "#e4e7eb"}
SEQ = ["#0b3c5d", "#c58b2b", "#2a7f62", "#5b6c8f", "#8c2f39", "#3c8dbc", "#7a5c99", "#6b7b8c"]

# ---- official white theme: navy accent, serif-free professional typography, light grids ----------
BG, PANEL, ACCENT, HEAD, INK, MUTED, LINE = ("#ffffff", "#f7f8fa", "#0b3c5d", "#0b3c5d", "#1f2933", "#52606d",
                                             "#e4e7eb")
FONT = "IBM Plex Sans, Inter, Segoe UI, Helvetica Neue, Arial, sans-serif"
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&display=swap');
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMarkdownContainer"],
button, input, textarea, select, label, p, li, td, th {
     font-family: 'IBM Plex Sans', 'Inter', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;}
.stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {background: #ffffff; color: #1f2933;}
[data-testid="stSidebar"] {background: #f7f8fa; border-right: 1px solid #e4e7eb;}
.block-container {padding-top: 1.4rem; max-width: 1400px;}
/* headings: navy, with a thin rule - formal report style */
[data-testid="stMain"] h2, [data-testid="stMain"] h3, [data-testid="stMain"] h4, [data-testid="stMain"] h5 {
     color: #0b3c5d !important; font-weight: 600 !important; letter-spacing: .1px;
     border-left: 3px solid #0b3c5d; padding: 2px 0 2px 10px !important; background: none;
     border-bottom: 1px solid #e4e7eb; border-radius: 0;}
[data-testid="stSidebar"] h3 {color: #0b3c5d !important; font-weight: 700 !important;}
[data-testid="stMain"] strong {color: #102a43;}
div[data-testid="stMetric"] {background: #ffffff; border-radius: 6px; padding: 12px 16px;
     border: 1px solid #e4e7eb; border-top: 3px solid #0b3c5d; box-shadow: 0 1px 2px rgba(16,42,67,.06);}
div[data-testid="stMetricLabel"] p {color: #52606d !important; font-weight: 600; text-transform: uppercase;
     font-size: .74rem !important; letter-spacing: .6px;}
div[data-testid="stMetricValue"] {font-size: 1.55rem; color: #102a43; font-weight: 600;
     font-variant-numeric: tabular-nums;}
.stTabs [data-baseweb="tab"] p {font-weight: 500; color: #52606d;}
.stTabs [aria-selected="true"] p {color: #0b3c5d !important; font-weight: 600;}
.stTabs [data-baseweb="tab-highlight"] {background-color: #0b3c5d;}
.rr-hero {background: #0b3c5d; color: white; padding: 26px 28px 20px 28px; border-radius: 6px; margin: 8px 0 16px 0;
     border-bottom: 4px solid #c58b2b;}
.rr-hero h1 {color: #ffffff !important; margin: 0; font-size: 1.75rem; font-weight: 600; letter-spacing: .2px;
     border: none !important; background: none !important; padding: 0 !important;}
.rr-hero p {margin: 4px 0 0 0; color: #d9e2ec;}
.rr-card {border: 1px solid #e4e7eb; border-radius: 6px; padding: 14px 18px; margin-bottom: 10px; background: #ffffff;
     box-shadow: 0 1px 2px rgba(16,42,67,.06);}
.rr-card h2 {background: none !important; border: none !important; padding-left: 0 !important; color: #102a43 !important;}
.rr-win {border-left: 5px solid #2a7f62;}
.rr-pill {display:inline-block; padding: 2px 10px; border-radius: 4px; font-size: .74rem; font-weight: 600;
     margin-right: 6px; background: #e8eef4; color: #0b3c5d; letter-spacing: .4px; text-transform: uppercase;}
.rr-insight {border: 1px solid #e4e7eb; border-left: 4px solid #0b3c5d; border-radius: 6px; padding: 10px 16px;
     background: #f7f8fa; margin-bottom: 12px; color: #1f2933;}
.rr-clock {font-variant-numeric: tabular-nums; font-size: .92rem; color: #1f2933;}
[data-testid="stImage"] img {border-radius: 4px; border: 1px solid #e4e7eb;}
[data-testid="stDataFrame"] {border: 1px solid #e4e7eb; border-radius: 4px;}
</style>
"""

# Plotly: one formal white template for every chart (thin light grids, navy titles, muted palette)
pio.templates["routeranker_official"] = go.layout.Template(pio.templates["plotly_white"])
pio.templates["routeranker_official"].layout.update(
    paper_bgcolor=BG, plot_bgcolor=BG, font=dict(family=FONT, color=INK, size=12),
    title=dict(font=dict(family=FONT, color=HEAD, size=15), x=0.0, xanchor="left"), colorway=SEQ,
    xaxis=dict(gridcolor="#eef1f4", zerolinecolor=LINE, linecolor="#cbd2d9", ticks="outside", tickcolor="#cbd2d9",
               title_font=dict(color=MUTED), tickfont=dict(color=MUTED)),
    yaxis=dict(gridcolor="#eef1f4", zerolinecolor=LINE, linecolor="#cbd2d9", title_font=dict(color=MUTED),
               tickfont=dict(color=MUTED)),
    legend=dict(bgcolor="rgba(255,255,255,0)", font=dict(color=INK)),
    hoverlabel=dict(bgcolor="#ffffff", bordercolor="#cbd2d9", font=dict(family=FONT, color=INK)),
    polar=dict(bgcolor=BG, radialaxis=dict(gridcolor=LINE, linecolor=LINE), angularaxis=dict(gridcolor=LINE)))
pio.templates.default = "routeranker_official"
MAP_STYLE = "carto-positron"


def chart(container, fig, **kwargs):
    """Render a Plotly figure with the app's official white template (not Streamlit's theme override)."""
    kwargs.setdefault("theme", None)
    return container.plotly_chart(fig, **kwargs)


def setup_page(title: str, subtitle: str, icon: str = "🚌"):
    """Inject the CSS theme and render the gradient page header."""
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(f'<div class="rr-hero"><h1>{icon} {title}</h1><p>{subtitle}</p></div>', unsafe_allow_html=True)


@st.cache_resource(show_spinner="Loading models and data ...")
def get_service() -> RouteRankerService | None:
    """Cached RouteRankerService (None if artefacts are missing)."""
    try:
        return RouteRankerService()
    except FileNotFoundError:
        return None


def require_service() -> RouteRankerService:
    """Return the service or stop the page with instructions to run the pipeline."""
    svc = get_service()
    if svc is None:
        st.error("Trained artefacts not found. Run the pipeline first:\n\n"
                 "`python backend/main.py train` and then `python eda/main.py` (from the project root).")
        st.stop()
    return svc


def fmt_ist(dt: datetime) -> str:
    """Format a datetime in IST, e.g. 'Fri 27 Nov 2026, 05:02 PM IST'."""
    return dt.astimezone(C.IST).strftime("%a %d %b %Y, %I:%M %p IST")


def ist_clock_sidebar():
    """Live IST clock (and network-local time) in the sidebar, refreshed every 30 s."""
    @st.fragment(run_every=30)
    def _clock():
        """Fragment body that renders the clock."""
        n = now_ist()
        st.sidebar.markdown(
            f"<div class='rr-clock'>🕒 <b>{n:%d %b %Y · %I:%M %p}</b> IST<br>"
            f"<span style='opacity:.7'>Network local: {ist_to_transit(n):%d %b %I:%M %p} (New York)</span></div>",
            unsafe_allow_html=True)
    _clock()


def date_hour_picker(svc: RouteRankerService, key: str, default_now: bool = True, show_hours: bool = True):
    """IST date/time picker -> returns (ist datetime, transit-local datetime, hour window)."""
    n = now_ist()
    c1, c2, c3 = st.columns([1.2, 1, 1.6])
    d = c1.date_input("Date (IST)", value=n.date(), key=f"{key}_d",
                      help="Pick today for a real-time forecast, a past date to compare against actuals, "
                           "or a future date for planning.")
    t = c2.time_input("Time (IST)", value=n.time().replace(second=0, microsecond=0), key=f"{key}_t", step=3600)
    dt_ist = datetime.combine(d, t).replace(tzinfo=C.IST)
    local = ist_to_transit(dt_ist)
    hours = (0, 23)
    if show_hours:
        mode = c3.selectbox("Time window", ["Selected hour ±1h", "AM peak (6-10)", "Midday (10-16)",
                                            "PM peak (16-20)", "Evening (20-24)", "Whole service day (5-24)"],
                            key=f"{key}_w")
        h = local.hour
        hours = {"Selected hour ±1h": (max(h - 1, 0), min(h + 1, 23)), "AM peak (6-10)": (6, 9),
                 "Midday (10-16)": (10, 15), "PM peak (16-20)": (16, 19), "Evening (20-24)": (20, 23),
                 "Whole service day (5-24)": (5, 23)}[mode]
    status = ("📡 **Real-time** (today)" if d == n.date() else
              "🔮 **Forecast** (future date)" if pd.Timestamp(local.date()) > svc.data_end else
              "📚 **Historical** (actuals available)" if pd.Timestamp(local.date()) >= svc.data_start else
              "🔮 **Model estimate** (before data window)")
    st.caption(f"{status} · You selected **{fmt_ist(dt_ist)}** → bus-network local time "
               f"**{local:%a %d %b %Y, %I:%M %p}** (America/New_York). Model hours {hours[0]:02d}:00–{hours[1] + 1:02d}:00 local.")
    return dt_ist, local, hours


def weight_picker(key: str) -> C.ScoreWeights:
    """Expander with presets and sliders for the RouteRank score weights."""
    with st.expander("⚖️ Scoring weights (how 'best' is defined)", expanded=False):
        preset = st.radio("Preset", list(PRESETS), horizontal=True, key=f"{key}_preset")
        w = PRESETS[preset]
        cols = st.columns(5)
        vals = {}
        for c, (k, v) in zip(cols, w.as_dict().items()):
            vals[k] = c.slider(k.title(), 0.0, 1.0, float(round(v, 2)), 0.05, key=f"{key}_{preset}_{k}")
        return C.ScoreWeights(**vals)


def route_map(svc: RouteRankerService, color_by: dict[str, str] | None = None, highlight: list[str] | None = None,
              height: int = 560, legend_title: str = "") -> go.Figure:
    """Route lines on an OpenStreetMap basemap (MapLibre). ``color_by`` maps route -> category."""
    info = svc.route_info.set_index("route_id")
    paths = svc.paths
    if highlight:
        paths = paths[paths["route_id"].isin(highlight)]
    fig = go.Figure()
    groups: dict[str, list] = {}
    for _, r in paths.iterrows():
        if not r["path"]:
            continue
        cat = color_by.get(r["route_id"], "Other") if color_by else r["route_id"]
        groups.setdefault(cat, []).append(r)
    palette = {**CLASS_COLORS}
    for i, (cat, rows) in enumerate(sorted(groups.items())):
        lats, lons, texts = [], [], []
        for r in rows:
            pts = json.loads(r["path"])
            lons += [p[0] for p in pts] + [None]
            lats += [p[1] for p in pts] + [None]
            name = info.at[r["route_id"], "route_long_name"] if r["route_id"] in info.index else ""
            texts += [f"{r['route_id']} - {name}"] * len(pts) + [None]
        col = palette.get(cat) or (info.at[cat, "route_color"] if (not color_by and cat in info.index) else SEQ[i % len(SEQ)])
        fig.add_trace(go.Scattermap(lat=lats, lon=lons, mode="lines", line=dict(width=3 if highlight else 1.6, color=col),
                                    name=str(cat), text=texts, hoverinfo="text"))
    fig.update_layout(map=dict(style=MAP_STYLE, center=dict(lat=40.70, lon=-73.93), zoom=9.6),
                      height=height, margin=dict(l=0, r=0, t=0, b=0), legend_title_text=legend_title,
                      legend=dict(bgcolor="rgba(255,255,255,.85)", font=dict(size=10, color="#1f2933")))
    return fig


def no_data_note():
    """Info box explaining the data window."""
    st.info("Data window: the model is trained on MTA hourly ridership; dates beyond the last published day "
            "are forecasts.")

# ====================================================================================================
# PAGE: Network Overview
# ====================================================================================================
def page_network_overview():
    """Network Overview page."""
    setup_page("Network Overview", "Live health of the bus network - segments, crowding and today's forecast (all times IST).")
    svc = require_service()
    ri = svc.route_info
    n = now_ist()
    local = ist_to_transit(n)
    today = svc.predict_day(local.date())

    c = st.columns(5)
    c[0].metric("Routes modelled", f"{len(ri):,}")
    c[1].metric("Avg daily boardings", f"{ri['avg_daily_ridership'].sum() / 1e6:.2f} M")
    c[2].metric("Forecast boardings today", f"{today['ridership'].sum() / 1e6:.2f} M",
                help=f"Forecast for {local:%a %d %b} (network local date) generated {fmt_ist(n)}")
    svc_hours = today[today["trips"] > 0]
    c[3].metric("Overcrowded route-hours today", f"{(svc_hours['pred_class'] == 'Overcrowded').mean():.1%}")
    c[4].metric("Underutilised route-hours today", f"{(svc_hours['pred_class'] == 'Underutilized').mean():.1%}")
    st.caption(f"Data window {svc.data_start:%d %b %Y} → {svc.data_end:%d %b %Y} · models built {svc.manifest['built_at_ist']} · "
               f"forecast generated {fmt_ist(n)}")

    left, right = st.columns([1.7, 1])
    with left:
        color_opt = st.radio("Colour routes by", ["Route segment (KMeans)", "Today's predicted status", "Borough",
                                                   "Route type"], horizontal=True)
        if color_opt.startswith("Route segment"):
            cmap = dict(zip(ri["route_id"], ri["cluster_name"]))
        elif color_opt.startswith("Today"):
            dom = (today[today["trips"] > 0].groupby("route_id")["pred_class"]
                   .agg(lambda s: "Overcrowded" if (s == "Overcrowded").mean() > .15 else
                        ("Underutilized" if (s == "Underutilized").mean() > .5 else "Balanced")))
            cmap = dom.to_dict()
        elif color_opt == "Borough":
            cmap = dict(zip(ri["route_id"], ri["borough"]))
        else:
            cmap = dict(zip(ri["route_id"], ri["route_type"]))
        chart(st, route_map(svc, cmap, height=540), width="stretch")
    with right:
        seg = ri.groupby("cluster_name").agg(routes=("route_id", "count"),
                                             daily_riders=("avg_daily_ridership", "sum"),
                                             productivity=("productivity", "median"),
                                             occupancy=("mean_occupancy", "median")).reset_index()
        st.markdown("**Route segments (KMeans)**")
        st.dataframe(seg.sort_values("daily_riders", ascending=False), hide_index=True, width="stretch",
                     column_config={"daily_riders": st.column_config.NumberColumn(format="%d"),
                                    "productivity": st.column_config.NumberColumn("riders/veh-h", format="%.0f"),
                                    "occupancy": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")})
        b = ri.groupby("borough")["avg_daily_ridership"].sum().reset_index()
        chart(st, px.pie(b, names="borough", values="avg_daily_ridership", hole=.55,
                               title="Daily ridership by borough")
                        .update_traces(textposition="inside", textinfo="percent")
                        .update_layout(height=300, margin=dict(t=40, b=0), uniformtext_minsize=10,
                                       uniformtext_mode="hide"),
                        width="stretch")

    st.subheader(f"Today's network forecast - {local:%A %d %b %Y} (local)")
    curve = today.groupby("hour").agg(ridership=("ridership", "sum")).reset_index()
    curve["IST time"] = [(pd.Timestamp(local.date()) + pd.Timedelta(hours=h)).tz_localize("America/New_York")
                         .tz_convert("Asia/Kolkata").strftime("%d %b %I %p") for h in curve["hour"]]
    fig = px.area(curve, x="hour", y="ridership", hover_data=["IST time"], labels={"hour": "Hour (network local)"})
    fig.add_vline(x=local.hour, line_dash="dash", line_color="red", annotation_text="now")
    if "ridership_actual" in today:
        act = today.groupby("hour")["ridership_actual"].sum().reset_index()
        fig.add_scatter(x=act["hour"], y=act["ridership_actual"], name="Actual", mode="lines+markers")
    chart(st, fig.update_layout(height=320), width="stretch")

    cls = today[today["trips"] > 0].groupby(["hour", "pred_class"]).size().reset_index(name="route_hours")
    chart(st, px.bar(cls, x="hour", y="route_hours", color="pred_class", color_discrete_map=CLASS_COLORS,
                           title="Predicted performance class by hour (classifier)").update_layout(height=320),
                    width="stretch")


# ====================================================================================================
# PAGE: Best Route Today (Live)
# ====================================================================================================
def page_best_route():
    """Best Route Today (Live) page."""
    setup_page("Best Route Today", "Real-time / date-specific prediction of the best bus route, why it wins, "
                                   "and validation against the alternatives.", "🏆")
    svc = require_service()
    ri = svc.route_info

    dt_ist, local, hours = date_hour_picker(svc, "best")

    st.markdown("##### Which routes should compete?")
    mode = st.radio("Candidate set", ["Journey: from stop A to stop B", "Borough / route type", "Hand-pick routes"],
                    horizontal=True, label_visibility="collapsed")
    candidates = None
    if mode.startswith("Journey"):
        c1, c2 = st.columns(2)
        o = c1.text_input("Origin stop / street contains", "FLATBUSH AV")
        d = c2.text_input("Destination stop / street contains", "ATLANTIC AV")
        pairs = svc.find_routes_between(o, d) if o and d else pd.DataFrame()
        if pairs.empty:
            st.warning("No direct route serves both places - try a broader street name (e.g. 'BROADWAY', "
                       "'MAIN ST', '125 ST').")
            st.stop()
        candidates = pairs["route_id"].tolist()
        with st.expander(f"{len(candidates)} direct routes found"):
            st.dataframe(pairs, hide_index=True, width="stretch")
    elif mode.startswith("Borough"):
        c1, c2 = st.columns(2)
        boro = c1.multiselect("Borough", sorted(ri["borough"].unique()), default=["Manhattan"])
        rtype = c2.multiselect("Route type", sorted(ri["route_type"].unique()), default=sorted(ri["route_type"].unique()))
        candidates = ri[ri["borough"].isin(boro or ri["borough"].unique()) & ri["route_type"].isin(rtype)]["route_id"].tolist()
    else:
        candidates = st.multiselect("Routes", svc.routes, default=svc.routes[:6], format_func=svc.route_label)
    if not candidates or len(candidates) < 2:
        st.info("Select at least two candidate routes.")
        st.stop()

    weights = weight_picker("best")


    @st.fragment(run_every=300 if dt_ist.date() == now_ist().date() else None)
    def results():
        gen = now_ist()
        pred = svc.predict_day(local.date())
        rank = svc.rank_routes(pred, hours, weights, candidates)
        if rank.empty:
            st.warning("None of the candidate routes runs in this time window.")
            return
        top = rank.iloc[0]
        st.markdown(f"<div class='rr-card rr-win'><span class='rr-pill'>BEST ROUTE</span>"
                    f"<span class='rr-pill'>{top['route_type']}</span><span class='rr-pill'>{top['borough']}</span>"
                    f"<h2 style='margin:.3rem 0'>🚌 {top['route_id']} - {top['route_long_name']}</h2>"
                    f"RouteRank score <b>{top['score']:.1f}/100</b> · window {hours[0]:02d}:00–{hours[1] + 1:02d}:00 local "
                    f"· forecast generated <b>{fmt_ist(gen)}</b></div>", unsafe_allow_html=True)
        m = st.columns(6)
        m[0].metric("Predicted riders (window)", f"{top['riders']:,.0f}")
        m[1].metric("Productivity", f"{top['productivity']:.0f}/veh-h")
        m[2].metric("Avg speed", f"{top['speed']:.1f} mph")
        m[3].metric("Reliability", f"{top['reliability']:.0%}")
        m[4].metric("Avg wait", f"{top['avg_wait_min']:.1f} min")
        m[5].metric("P(not crowded)", f"{top['comfort']:.0%}")

        t1, t2, t3, t4 = st.tabs(["💡 Why it's the best", "📊 Compare with alternatives", "⏱️ Hourly forecast",
                                  "✅ Validation (back-test)"])
        with t1:
            for line in svc.explain(rank, weights):
                st.markdown(line)
            chart(st, route_map(svc, {r: ("Best" if r == top["route_id"] else "Alternative") for r in candidates},
                                      highlight=candidates[:40], height=380), width="stretch")
        with t2:
            show = rank.head(12)
            fig = go.Figure()
            for i, (_, r) in enumerate(show.head(5).iterrows()):
                fig.add_trace(go.Scatterpolar(r=[r[f"{c}_pct"] for c in COMPONENTS] + [r[f"{COMPONENTS[0]}_pct"]],
                                              theta=[c.title() for c in COMPONENTS] + [COMPONENTS[0].title()],
                                              fill="toself" if i == 0 else None, name=r["route_id"],
                                              line=dict(color=SEQ[i], width=3 if i == 0 else 1.5)))
            fig.update_layout(polar=dict(radialaxis=dict(range=[0, 100])), height=420,
                              title="Percentile profile - top 5 (higher is better)")
            c1, c2 = st.columns([1, 1.2])
            chart(c1, fig, width="stretch")
            bar = px.bar(show, x="score", y="route_id", orientation="h", color="score", color_continuous_scale="Blues",
                         hover_data=["route_long_name", "riders", "productivity", "speed", "reliability"],
                         title="RouteRank score")
            chart(c2, bar.update_layout(yaxis=dict(autorange="reversed"), height=420), width="stretch")
            st.dataframe(rank[["rank", "route_id", "route_long_name", "score", "riders", "productivity", "speed",
                               "reliability", "frequency", "avg_wait_min", "mean_occupancy", "comfort"]],
                         hide_index=True, width="stretch",
                         column_config={"score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f"),
                                        "riders": st.column_config.NumberColumn(format="%d"),
                                        "productivity": st.column_config.NumberColumn(format="%.0f"),
                                        "speed": st.column_config.NumberColumn("mph", format="%.1f"),
                                        "reliability": st.column_config.NumberColumn(format="%.2f"),
                                        "frequency": st.column_config.NumberColumn("buses/h", format="%.1f"),
                                        "avg_wait_min": st.column_config.NumberColumn("wait min", format="%.1f"),
                                        "mean_occupancy": st.column_config.NumberColumn("load", format="%.2f"),
                                        "comfort": st.column_config.NumberColumn("P(not crowded)", format="%.2f")})
        with t3:
            top5 = rank["route_id"].head(5).tolist()
            p = pred[pred["route_id"].isin(top5)].copy()
            p["IST"] = [(pd.Timestamp(local.date()) + pd.Timedelta(hours=h)).tz_localize("America/New_York")
                        .tz_convert("Asia/Kolkata").strftime("%d %b %I:%M %p") for h in p["hour"]]
            fig = px.line(p, x="hour", y="ridership", color="route_id", markers=True, hover_data=["IST", "trips", "occupancy"],
                          title="Forecast boardings per hour (network local hour; hover shows IST)")
            fig.add_vrect(x0=hours[0] - .5, x1=hours[1] + .5, fillcolor="green", opacity=.08, line_width=0)
            if "ridership_actual" in p:
                for i, rid in enumerate(top5):
                    a = p[p["route_id"] == rid]
                    fig.add_scatter(x=a["hour"], y=a["ridership_actual"], mode="markers", name=f"{rid} actual",
                                    marker=dict(symbol="x", color=SEQ[i]))
            chart(st, fig, width="stretch")
            fig2 = px.line(p, x="hour", y="occupancy", color="route_id", title="Predicted occupancy (load / capacity)")
            fig2.add_hline(y=0.85, line_dash="dash", line_color="red", annotation_text="overcrowded")
            fig2.add_hline(y=0.25, line_dash="dash", line_color="gray", annotation_text="underutilised")
            chart(st, fig2, width="stretch")
        with t4:
            st.caption("For the previous same-weekday dates in the historical data, all candidates are re-scored using "
                       "ACTUAL ridership. A good recommendation keeps a top rank on real data, and the forecast error "
                       "for the recommended route should be small.")
            v = svc.validate(top["route_id"], local.date(), hours, candidates, weights)
            if v.empty:
                st.info("No comparable historical dates available.")
            else:
                k = st.columns(4)
                k[0].metric("Weeks checked", len(v))
                k[1].metric("Median rank on actuals", f"{v['rank_on_actuals'].median():.0f} / {v['candidates'].iloc[0]}")
                k[2].metric("Top-3 hit rate", f"{(v['rank_on_actuals'] <= 3).mean():.0%}")
                k[3].metric("Mean abs % error", f"{v['abs_pct_error'].mean():.1f}%")
                st.dataframe(v, hide_index=True, width="stretch")
                chart(st, px.bar(v, x="date", y=["predicted_riders", "actual_riders"], barmode="group",
                                       title=f"{top['route_id']}: predicted vs actual riders in the window"),
                                width="stretch")


    results()


# ====================================================================================================
# PAGE: Productivity Ranking
# ====================================================================================================
def page_productivity_ranking():
    """Productivity Ranking page."""
    setup_page("Productivity Ranking", "League table of routes - boardings per vehicle-hour, crowding, speed and "
                                       "reliability, for any date (IST).", "📈")
    svc = require_service()
    ri = svc.route_info

    basis = st.radio("Ranking basis", ["Forecast for a selected date", "Historical average (whole data window)"],
                     horizontal=True)
    c1, c2 = st.columns(2)
    boro = c1.multiselect("Borough filter", sorted(ri["borough"].unique()))
    rtype = c2.multiselect("Route-type filter", sorted(ri["route_type"].unique()))
    mask = ri["borough"].isin(boro or ri["borough"].unique()) & ri["route_type"].isin(rtype or ri["route_type"].unique())
    cand = ri.loc[mask, "route_id"].tolist()

    if basis.startswith("Forecast"):
        dt_ist, local, hours = date_hour_picker(svc, "prod")
        weights = weight_picker("prod")
        pred = svc.predict_day(local.date())
        rank = svc.rank_routes(pred, hours, weights, cand)
        val_col, val_name = "productivity", "Boardings per vehicle-hour"
    else:
        rank = ri[ri["route_id"].isin(cand)].copy()
        rank["score"] = (rank["productivity"].rank(pct=True) * 40 + rank["mean_speed_mph"].rank(pct=True) * 20 +
                         rank["reliability"].rank(pct=True) * 20 + (1 - rank["pct_hours_overcrowded"]).rank(pct=True) * 20)
        rank = rank.sort_values("score", ascending=False)
        rank["rank"] = range(1, len(rank) + 1)
        val_col, val_name = "productivity", "Boardings per vehicle-hour"

    n = st.slider("Show top / bottom N", 5, 40, 15)
    a, b = st.columns(2)
    chart(a, px.bar(rank.nlargest(n, val_col), x=val_col, y="route_id", orientation="h", color="route_type",
                          title=f"🟢 Most productive - {val_name}").update_layout(yaxis=dict(autorange="reversed"), height=480),
                   width="stretch")
    chart(b, px.bar(rank.nsmallest(n, val_col), x=val_col, y="route_id", orientation="h", color="route_type",
                          title=f"🔴 Least productive - {val_name}").update_layout(yaxis=dict(autorange="reversed"), height=480),
                   width="stretch")

    if basis.startswith("Forecast"):
        fig = px.scatter(rank, x="productivity", y="comfort", size="riders", color="borough", hover_name="route_id",
                         hover_data=["route_long_name", "score"], title="Efficiency vs comfort (bubble = predicted riders)")
        chart(st, fig, width="stretch")
        cols = ["rank", "route_id", "route_long_name", "borough", "route_type", "cluster_name", "score", "riders",
                "productivity", "speed", "reliability", "frequency", "mean_occupancy", "comfort"]
    else:
        fig = px.scatter(rank, x="productivity", y="mean_occupancy", size="avg_daily_ridership", color="cluster_name",
                         hover_name="route_id", title="Productivity vs average occupancy (bubble = daily riders)")
        chart(st, fig, width="stretch")
        cols = ["rank", "route_id", "route_long_name", "borough", "route_type", "cluster_name", "score",
                "avg_daily_ridership", "productivity", "mean_speed_mph", "reliability", "mean_occupancy",
                "pct_hours_overcrowded", "pct_hours_underutilized", "trend_4w_pct"]
    st.dataframe(rank[cols], hide_index=True, width="stretch", height=520,
                 column_config={"score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f")})
    st.download_button("⬇️ Download ranking (CSV)", rank[cols].to_csv(index=False), "routeranker_ranking.csv", "text/csv")


# ====================================================================================================
# PAGE: Route Comparison
# ====================================================================================================
def page_route_comparison():
    """Route Comparison page."""
    setup_page("Route Comparison", "Side-by-side comparison of 2-6 routes: forecasts, crowding, speed, "
                                   "reliability and history.", "⚖️")
    svc = require_service()
    ri = svc.route_info.set_index("route_id")

    default = [r for r in ["M15+", "M15", "B46", "BX12+", "Q58"] if r in svc.routes][:3] or svc.routes[:3]
    sel = st.multiselect("Routes to compare", svc.routes, default=default, max_selections=6, format_func=svc.route_label)
    if len(sel) < 2:
        st.info("Pick at least two routes.")
        st.stop()
    dt_ist, local, hours = date_hour_picker(svc, "cmp")
    pred = svc.predict_day(local.date(), None)
    p = pred[pred["route_id"].isin(sel)]
    rank = svc.rank_routes(pred, hours, None, sel)

    st.subheader("Key indicators")
    kp = ri.loc[sel, ["route_long_name", "route_type", "borough", "cluster_name", "length_mi", "n_stops",
                      "avg_daily_ridership", "productivity", "mean_speed_mph", "reliability", "mean_occupancy",
                      "pct_hours_overcrowded", "pct_hours_underutilized", "weekend_ratio", "trend_4w_pct"]]
    num = kp.select_dtypes("number").columns
    kp[num] = kp[num].round(2)
    st.dataframe(kp.T.astype(str), width="stretch")

    c1, c2 = st.columns(2)
    fig = go.Figure()
    for i, (_, r) in enumerate(rank.iterrows()):
        fig.add_trace(go.Scatterpolar(r=[r[f"{c}_pct"] for c in COMPONENTS] + [r[f"{COMPONENTS[0]}_pct"]],
                                      theta=[c.title() for c in COMPONENTS] + [COMPONENTS[0].title()],
                                      name=f"{r['route_id']} ({r['score']:.0f})", line=dict(color=SEQ[i % 8])))
    fig.update_layout(title="Score components for the window (rank among selected)", height=420,
                      polar=dict(radialaxis=dict(range=[0, 100])))
    chart(c1, fig, width="stretch")
    chart(c2, route_map(svc, {r: r for r in sel}, highlight=sel, height=420), width="stretch")

    c1, c2 = st.columns(2)
    chart(c1, px.line(p, x="hour", y="ridership", color="route_id", markers=True,
                            title=f"Forecast boardings - {local:%a %d %b}"), width="stretch")
    chart(c2, px.line(p, x="hour", y="occupancy", color="route_id", markers=True,
                            title="Predicted occupancy").add_hline(y=.85, line_dash="dash", line_color="red"),
                    width="stretch")
    c1, c2 = st.columns(2)
    chart(c1, px.line(p, x="hour", y="speed_mph", color="route_id", title="Expected speed by hour (mph)"),
                    width="stretch")
    chart(c2, px.bar(p, x="hour", y="trips", color="route_id", barmode="group",
                           title="Scheduled buses per hour"), width="stretch")

    st.subheader("Historical behaviour")
    h = svc.history[svc.history["route_id"].isin(sel)]
    daily = h.groupby(["route_id", "date"])["ridership"].sum().reset_index()
    daily["7-day avg"] = daily.groupby("route_id")["ridership"].transform(lambda s: s.rolling(7, min_periods=1).mean())
    chart(st, px.line(daily, x="date", y="7-day avg", color="route_id", title="Daily ridership (7-day average)"),
                    width="stretch")
    dow = h.groupby(["route_id", "dow"])["ridership"].sum() / h.groupby(["route_id", "dow"])["date"].nunique()
    dow = dow.reset_index(name="avg_riders")
    dow["day"] = dow["dow"].map(dict(enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])))
    c1, c2 = st.columns(2)
    chart(c1, px.bar(dow, x="day", y="avg_riders", color="route_id", barmode="group",
                           title="Average daily riders by weekday"), width="stretch")
    cls = h.dropna(subset=["perf_class"]).groupby(["route_id", "perf_class"]).size().reset_index(name="n")
    cls["share"] = cls["n"] / cls.groupby("route_id")["n"].transform("sum")
    chart(c2, px.bar(cls, x="route_id", y="share", color="perf_class",
                           color_discrete_map={"Underutilized": "#9aa5b1", "Balanced": "#2a7f62", "Overcrowded": "#ef4444"},
                           title="Share of service hours by performance class"), width="stretch")


# ====================================================================================================
# PAGE: Historical Replay
# ====================================================================================================
def page_historical_replay():
    """Historical Replay page."""
    setup_page("Historical Replay", "Replay any past day hour by hour - actual boardings and crowding across the "
                                    "network, versus what the model predicted.", "⏪")
    svc = require_service()
    ri = svc.route_info

    d = st.date_input("Day to replay (network local date)", value=svc.data_end.date(),
                      min_value=svc.data_start.date(), max_value=svc.data_end.date())
    day = pd.Timestamp(d)
    pred = svc.predict_day(day)
    if "ridership_actual" not in pred:
        st.warning("No actuals for this date.")
        st.stop()
    pred = pred.dropna(subset=["ridership_actual"])
    c = st.columns(4)
    c[0].metric("Actual boardings", f"{pred['ridership_actual'].sum():,.0f}")
    c[1].metric("Model forecast", f"{pred['ridership'].sum():,.0f}",
                f"{(pred['ridership'].sum() / max(pred['ridership_actual'].sum(), 1) - 1):+.1%}")
    c[2].metric("Route-hour MAE", f"{(pred['ridership'] - pred['ridership_actual']).abs().mean():.1f}")
    svc_h = pred[pred["trips"] > 0]
    c[3].metric("Class accuracy", f"{(svc_h['pred_class'] == svc_h['perf_class_actual']).mean():.1%}")

    m = pred.merge(ri[["route_id", "latitude", "longitude", "route_long_name"]], on="route_id")
    m["IST"] = [(day + pd.Timedelta(hours=h)).tz_localize("America/New_York").tz_convert("Asia/Kolkata")
                .strftime("%d %b %I %p IST") for h in m["hour"]]
    m["status"] = m["perf_class_actual"].fillna("No service")
    m["size"] = m["ridership_actual"].clip(lower=1)
    m = m.sort_values("hour")
    fig = px.scatter_map(m, lat="latitude", lon="longitude", size="size", color="status", animation_frame="hour",
                         hover_name="route_id", hover_data={"route_long_name": True, "ridership_actual": ":.0f",
                                                            "ridership": ":.0f", "IST": True, "size": False},
                         color_discrete_map=CLASS_COLORS, size_max=28, zoom=9.6, height=600,
                         center=dict(lat=40.70, lon=-73.93), map_style=MAP_STYLE,
                         title="Press ▶ to replay: bubble = actual boardings, colour = actual status")
    chart(st, fig, width="stretch")

    net = pred.groupby("hour")[["ridership_actual", "ridership"]].sum().reset_index()
    chart(st, px.line(net, x="hour", y=["ridership_actual", "ridership"], markers=True,
                            title="Network boardings: actual vs forecast",
                            labels={"value": "boardings", "variable": ""}), width="stretch")

    hr = st.slider("Inspect hour", 0, 23, 8)
    snap = pred[pred["hour"] == hr].sort_values("ridership_actual", ascending=False)
    st.dataframe(snap[["route_id", "ridership_actual", "ridership", "trips", "occupancy_actual", "perf_class_actual",
                       "pred_class"]].head(40), hide_index=True, width="stretch")


# ====================================================================================================
# PAGE: EDA Insights
# ====================================================================================================
def page_eda_insights():
    """EDA Insights page."""
    setup_page("EDA Insights", "Exploratory data analysis - high-traffic windows, density heatmaps, distributions, "
                               "correlations, outliers and overlaps.", "🔍")
    svc = require_service()
    eda_file = C.EDA_DIR / "eda_summary.json"
    if not eda_file.exists():
        st.warning("EDA outputs not found - run `python eda/main.py`.")
        st.stop()
    eda = json.loads((C.EDA_DIR / "eda_summary.json").read_text())
    h = svc.history

    k = st.columns(4)
    k[0].metric("Route-hour records", f"{eda['rows']:,}")
    k[1].metric("Days", eda["days"])
    k[2].metric("Total boardings", f"{eda['total_boardings'] / 1e6:,.1f} M")
    k[3].metric("IQR outlier route-days", f"{eda['iqr_outliers']['outlier_share']:.1%}")
    st.caption(f"Granularity: {eda['granularity']} · {eda['date_range'][0]} → {eda['date_range'][1]}")

    tabs = st.tabs(["Temporal patterns", "Route density", "Distributions", "Correlation", "Overlap & under-use",
                    "Statistics", "Static figures"])
    with tabs[0]:
        curve = h.groupby(["day_type", "hour"])["ridership"].sum() / h.groupby(["day_type", "hour"])["date"].nunique()
        chart(st, px.line(curve.reset_index(name="avg"), x="hour", y="avg", color="day_type", markers=True,
                                title="Hourly ridership curve by day type"), width="stretch")
        pw = pd.DataFrame(eda["peak_windows"]).T
        st.dataframe(pw, width="stretch")
        daily = h.groupby("date")["ridership"].sum().reset_index()
        daily["7-day mean"] = daily["ridership"].rolling(7, center=True).mean()
        chart(st, px.line(daily, x="date", y=["ridership", "7-day mean"], title="Daily network ridership"),
                        width="stretch")
    with tabs[1]:
        dt = st.radio("Day type", ["Weekday", "Saturday", "Sunday"], horizontal=True)
        top = st.slider("Routes", 10, 80, 35)
        sub = h[h["day_type"] == dt]
        mat = sub.pivot_table(index="route_id", columns="hour", values="ridership", aggfunc="mean")
        mat = mat.loc[mat.sum(axis=1).nlargest(top).index]
        chart(st, px.imshow(mat, aspect="auto", color_continuous_scale="Blues", height=24 * top + 120,
                                  title=f"Route density heatmap ({dt})"), width="stretch")
    with tabs[2]:
        smp = h.dropna(subset=["occupancy"]).sample(min(200000, len(h)), random_state=1)
        f = px.histogram(smp, x=smp["occupancy"].clip(upper=2), nbins=80, color="perf_class",
                         title="Occupancy distribution (sample)")
        chart(st, f, width="stretch")
        chart(st, px.box(svc.route_info, x="route_type", y="productivity", color="route_type", points="all",
                               hover_name="route_id", title="Productivity by route type"), width="stretch")
    with tabs[3]:
        corr = pd.DataFrame(eda["spearman_correlation"])
        chart(st, px.imshow(corr, text_auto=".2f", color_continuous_scale="RdBu_r", zmin=-1, zmax=1,
                                  title="Spearman correlation of route KPIs", height=620), width="stretch")
    with tabs[4]:
        st.markdown("**Most overlapping route pairs (stop-set Jaccard)**")
        st.dataframe(pd.DataFrame(eda["top_overlaps"]), hide_index=True, width="stretch")
        st.markdown("**Routes underutilised in > 60 % of service hours**")
        u = svc.route_info[svc.route_info["route_id"].isin(eda["underutilized_routes"])]
        st.dataframe(u[["route_id", "route_long_name", "avg_daily_ridership", "productivity", "mean_occupancy",
                        "pct_hours_underutilized"]], hide_index=True, width="stretch")
    with tabs[5]:
        st.dataframe(pd.DataFrame(eda["descriptive_stats"]).T, width="stretch")
        st.json(eda["iqr_outliers"])
        st.json(eda["cleaning_report"], expanded=False)
    with tabs[6]:
        figs = [v for v in eda["figures"].values() if v]
        for i in range(0, len(figs), 2):
            cols = st.columns(2)
            for c, f in zip(cols, figs[i:i + 2]):
                c.image(str(ROOT / f), width="stretch")


# ====================================================================================================
# PAGE: Scenario Simulator
# ====================================================================================================
def page_scenario_simulator():
    """Scenario Simulator page."""
    setup_page("Scenario Simulator", "What-if analysis: change demand, frequency, speed (bus lanes) or vehicle size "
                                     "and compare current vs simulated route loads.", "🧪")
    svc = require_service()
    ri = svc.route_info

    dt_ist, local, _ = date_hour_picker(svc, "sim", show_hours=False)
    pred = svc.predict_day(local.date())

    with st.form("scenario"):
        c1, c2 = st.columns([1.4, 1])
        scope = c1.radio("Apply to", ["Selected routes", "A borough", "Whole network"], horizontal=True)
        routes = c1.multiselect("Routes", svc.routes, default=[r for r in ["B46", "M15", "BX12"] if r in svc.routes],
                                format_func=svc.route_label)
        boro = c1.selectbox("Borough", sorted(ri["borough"].unique()))
        hours = c2.slider("Hours (network local)", 0, 23, (6, 20))
        demand = c2.slider("Demand change %", -50, 100, 15, 5)
        freq = c2.slider("Frequency multiplier", 0.25, 3.0, 1.25, 0.05)
        speed = c2.slider("Speed change % (e.g. bus lane)", -30, 50, 0, 5)
        cap = c2.selectbox("Vehicle", ["Unchanged", "Standard 40-ft (65)", "Articulated 60-ft (95)", "Coach (57)"])
        st.form_submit_button("▶ Run simulation", type="primary")

    sel = routes if scope == "Selected routes" else (
        ri.loc[ri["borough"] == boro, "route_id"].tolist() if scope == "A borough" else None)
    cap_val = {"Unchanged": None, "Standard 40-ft (65)": 65, "Articulated 60-ft (95)": 95, "Coach (57)": 57}[cap]
    sim = simulate_scenario(pred, demand, freq, speed, cap_val, sel, hours)
    s = sim[sim["in_scenario"] & (sim["trips"] > 0)]
    if s.empty:
        st.warning("No scheduled service for this selection.")
        st.stop()


    def share(col, cls):
        return (s[col] == cls).mean()


    k = st.columns(5)
    k[0].metric("Riders", f"{s['ridership_sim'].sum():,.0f}", f"{s['ridership_sim'].sum() - s['ridership'].sum():+,.0f}")
    k[1].metric("Bus trips", f"{s['trips_sim'].sum():,.0f}", f"{s['trips_sim'].sum() - s['trips'].sum():+,.0f}")
    k[2].metric("Overcrowded hours", f"{share('perf_class_sim', 'Overcrowded'):.1%}",
                f"{(share('perf_class_sim', 'Overcrowded') - share('perf_class', 'Overcrowded')) * 100:+.1f} pp",
                delta_color="inverse")
    k[3].metric("Avg wait", f"{s['avg_wait_min_sim'].mean():.1f} min",
                f"{s['avg_wait_min_sim'].mean() - s['avg_wait_min'].mean():+.1f}", delta_color="inverse")
    k[4].metric("Vehicle-hours", f"{s['revenue_hours_sim'].sum():,.0f}",
                f"{s['revenue_hours_sim'].sum() - s['revenue_hours'].sum():+,.0f}", delta_color="inverse")

    hr = s.groupby("hour")[["occupancy", "occupancy_sim"]].mean().reset_index()
    fig = go.Figure([go.Scatter(x=hr["hour"], y=hr["occupancy"], name="Current", line=dict(color="#9aa5b1", width=3)),
                     go.Scatter(x=hr["hour"], y=hr["occupancy_sim"], name="Simulated", line=dict(color="#c58b2b", width=3))])
    fig.add_hline(y=.85, line_dash="dash", line_color="red", annotation_text="overcrowded")
    fig.add_hline(y=.25, line_dash="dash", line_color="gray", annotation_text="underutilised")
    fig.update_layout(title="Current vs simulated mean occupancy by hour", height=380)
    chart(st, fig, width="stretch")

    c1, c2 = st.columns(2)
    dist = (s.melt(value_vars=["perf_class", "perf_class_sim"], var_name="scenario", value_name="class")
            .replace({"perf_class": "Current", "perf_class_sim": "Simulated"}))
    chart(c1, px.histogram(dist, x="scenario", color="class", barnorm="percent", color_discrete_map=CLASS_COLORS,
                                 title="Route-hour class mix"), width="stretch")
    r = s.groupby("route_id").agg(now=("occupancy", "max"), sim=("occupancy_sim", "max")).reset_index().nlargest(25, "now")
    chart(c2, px.bar(r, x="route_id", y=["now", "sim"], barmode="group",
                           title="Peak occupancy per route: current vs simulated"), width="stretch")
    st.dataframe(s[["route_id", "hour", "ridership", "ridership_sim", "trips", "trips_sim", "occupancy", "occupancy_sim",
                    "perf_class", "perf_class_sim", "avg_wait_min", "avg_wait_min_sim"]],
                 hide_index=True, width="stretch", height=360)


# ====================================================================================================
# PAGE: Optimisation Actions
# ====================================================================================================
def page_recommendations():
    """Optimisation Actions page."""
    setup_page("Optimisation Actions", "Model-driven recommendations: frequency changes, merges and splits, with "
                                       "current vs optimised loads.", "🛠️")
    svc = require_service()

    dt_ist, local, _ = date_hour_picker(svc, "rec", show_hours=False)
    opt, rec, imp = svc.recommendations(local.date())

    k = st.columns(5)
    k[0].metric("Overcrowded route-hours", f"{imp['overcrowded_share_opt']:.1%}",
                f"{(imp['overcrowded_share_opt'] - imp['overcrowded_share_now']) * 100:+.1f} pp", delta_color="inverse")
    k[1].metric("Underutilised route-hours", f"{imp['underutilized_share_opt']:.1%}",
                f"{(imp['underutilized_share_opt'] - imp['underutilized_share_now']) * 100:+.1f} pp", delta_color="inverse")
    k[2].metric("Balanced route-hours", f"{imp['balanced_share_opt']:.1%}",
                f"{(imp['balanced_share_opt'] - imp['balanced_share_now']) * 100:+.1f} pp")
    k[3].metric("Vehicle-hours", f"{imp['veh_hours_opt']:,.0f}", f"{imp['veh_hours_opt'] - imp['veh_hours_now']:+,.0f}",
                delta_color="inverse")
    k[4].metric("Productivity", f"{imp['productivity_opt']:.0f}/veh-h", f"{imp['productivity_opt'] - imp['productivity_now']:+.1f}")

    acts = rec["action"].str.split(" \\+ ").explode().str.replace(r"Merge with .*", "Merge", regex=True)
    c1, c2 = st.columns([1, 1.6])
    chart(c1, px.pie(acts.value_counts().reset_index(), names="action", values="count", hole=.5,
                           title="Recommended actions"), width="stretch")
    hr = opt[opt["trips"] > 0].groupby("hour")[["trips", "trips_opt"]].sum().reset_index()
    fig = go.Figure([go.Bar(x=hr["hour"], y=hr["trips"], name="Current schedule", marker_color="#9aa5b1"),
                     go.Bar(x=hr["hour"], y=hr["trips_opt"], name="Optimised", marker_color="#0b3c5d")])
    chart(c2, fig.update_layout(title="Network trips per hour: current vs optimised", barmode="group"),
                    width="stretch")

    flt = st.multiselect("Filter actions", sorted(acts.unique()))
    show = rec if not flt else rec[rec["action"].str.contains("|".join(flt))]
    st.dataframe(show[["route_id", "action", "rationale", "priority", "ridership", "trips_now", "trips_opt", "trips_added",
                       "trips_removed", "peak_occupancy_now", "peak_occupancy_opt", "productivity_now",
                       "productivity_opt", "cluster_name"]],
                 hide_index=True, width="stretch", height=460,
                 column_config={"rationale": st.column_config.TextColumn(width="large"),
                                "ridership": st.column_config.NumberColumn("pred riders", format="%d"),
                                "peak_occupancy_now": st.column_config.NumberColumn(format="%.2f"),
                                "peak_occupancy_opt": st.column_config.NumberColumn(format="%.2f"),
                                "productivity_now": st.column_config.NumberColumn(format="%.0f"),
                                "productivity_opt": st.column_config.NumberColumn(format="%.0f")})
    st.download_button("⬇️ Download action plan (CSV)", show.to_csv(index=False), "routeranker_actions.csv")

    st.subheader("Drill into a route")
    rid = st.selectbox("Route", rec["route_id"], format_func=svc.route_label)
    o = opt[opt["route_id"] == rid]
    c1, c2 = st.columns(2)
    chart(c1, px.bar(o, x="hour", y=["trips", "trips_opt"], barmode="group", title=f"{rid}: trips per hour"),
                    width="stretch")
    f2 = px.line(o, x="hour", y=["occupancy", "occupancy_opt"], markers=True, title=f"{rid}: occupancy current vs optimised")
    chart(c2, f2.add_hline(y=.85, line_dash="dash", line_color="red"), width="stretch")

    st.subheader("Overlapping route pairs (merge screening)")
    st.dataframe(svc.overlap.head(40), hide_index=True, width="stretch")


# ====================================================================================================
# PAGE: Model Performance
# ====================================================================================================
def page_model_performance():
    """Model Performance page."""
    setup_page("Model Performance", "Clustering (KMeans, DBSCAN), classification (Random Forest vs XGBoost) and "
                                    "forecasting (XGBoost vs Random Forest vs baseline).", "🤖")
    svc = require_service()
    M = svc.metrics
    ri = svc.route_info

    t1, t2, t3 = st.tabs(["🧩 Clustering", "🏷️ Classification", "📉 Forecasting"])
    with t1:
        km, db = M["clustering"]["kmeans"], M["clustering"]["dbscan"]
        k = st.columns(5)
        k[0].metric("KMeans k", km["k"]); k[1].metric("Silhouette", f"{km['silhouette']:.3f}")
        k[2].metric("Davies-Bouldin", f"{km['davies_bouldin']:.3f}")
        k[3].metric("DBSCAN clusters", db["n_clusters"]); k[4].metric("DBSCAN outlier routes", db["n_outliers"])
        ks = pd.DataFrame(M["clustering"]["k_selection"])
        c1, c2 = st.columns(2)
        chart(c1, px.line(ks, x="k", y=["silhouette"], markers=True, title="Silhouette vs k"), width="stretch")
        chart(c2, px.line(ks, x="k", y="inertia", markers=True, title="Elbow - inertia vs k"), width="stretch")
        chart(st, px.scatter(ri, x="pc1", y="pc2", color="cluster_name", symbol=ri["dbscan_outlier"].map({0: "core", 1: "DBSCAN outlier"}),
                                   hover_name="route_id", size="avg_daily_ridership", height=520,
                                   title="Route segments in PCA space (symbol = DBSCAN outlier)"), width="stretch")
        prof = ri.groupby("cluster_name")[["avg_daily_ridership", "productivity", "mean_occupancy", "mean_speed_mph",
                                           "am_peak_share", "weekend_ratio", "length_mi", "reliability"]].median()
        st.dataframe(prof.style.background_gradient(axis=0, cmap="Blues"), width="stretch")
        st.markdown("**DBSCAN outliers (atypical routes)**: " + ", ".join(ri.loc[ri["dbscan_outlier"] == 1, "route_id"]))
    with t2:
        cl = M["classification"]
        st.success(f"Selected model: **{cl['best']}** (highest macro-F1 on the {C.VALIDATION_DAYS}-day hold-out).")
        rows = [{"model": m, "accuracy": cl[m]["accuracy"], "balanced_accuracy": cl[m]["balanced_accuracy"],
                 "f1_macro": cl[m]["f1_macro"], "f1_weighted": cl[m]["f1_weighted"], "train_rows": cl[m]["train_rows"],
                 "train_seconds": cl[m]["train_seconds"]} for m in ("RandomForest", "XGBoost")]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        for c, m in zip((c1, c2), ("RandomForest", "XGBoost")):
            cm = pd.DataFrame(cl[m]["confusion_matrix"], index=C.CLASS_LABELS, columns=C.CLASS_LABELS)
            chart(c, px.imshow(cm.div(cm.sum(axis=1), axis=0), text_auto=".2f", color_continuous_scale="Blues",
                                     title=f"{m} - normalised confusion matrix", labels=dict(x="Predicted", y="Actual")),
                           width="stretch")
            c.dataframe(pd.DataFrame(cl[m]["report"]).T.round(3), width="stretch")
        imp = pd.Series(cl["feature_importance"][cl["best"]]).head(20).reset_index()
        imp.columns = ["feature", "importance"]
        chart(st, px.bar(imp, x="importance", y="feature", orientation="h", title="Feature importance")
                        .update_layout(yaxis=dict(autorange="reversed"), height=520), width="stretch")
    with t3:
        fc = M["forecasting"]
        st.success(f"Selected model: **{fc['best']}** - " + fc.get("selection_rule", "lowest MAE on the hold-out") + ".")
        sizes = {m: fc[m].get("model_size_mb") for m in ("RandomForest", "XGBoost")}
        if all(sizes.values()):
            st.caption(f"Model size in memory: Random Forest ≈ {sizes['RandomForest']:,.0f} MB · "
                       f"XGBoost ≈ {sizes['XGBoost']:,.0f} MB")
        rows = [{"model": m, **{k: fc[m][k] for k in ("mae", "rmse", "r2", "wape")}}
                for m in ("SeasonalProfileBaseline", "RandomForest", "XGBoost")]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        vp = pd.read_parquet(C.PROCESSED_DIR / "validation_predictions.parquet")
        rid = st.selectbox("Route", sorted(vp["route_id"].unique()), format_func=svc.route_label)
        r = vp[vp["route_id"] == rid]
        chart(st, px.line(r, x="ts", y=["ridership", "pred"], title=f"{rid}: validation actual vs forecast"),
                        width="stretch")
        net = vp.groupby("ts")[["ridership", "pred"]].sum().reset_index()
        chart(st, px.line(net, x="ts", y=["ridership", "pred"], title="Network: validation actual vs forecast"),
                        width="stretch")
        imp = pd.Series(fc["feature_importance"][fc["best"]]).head(20).reset_index()
        imp.columns = ["feature", "importance"]
        chart(st, px.bar(imp, x="importance", y="feature", orientation="h", title="Forecaster feature importance")
                        .update_layout(yaxis=dict(autorange="reversed"), height=520), width="stretch")
        for f in ("forecast_fit", "forecast_comparison"):
            if f in M["figures"]:
                st.image(str(ROOT / M["figures"][f]), width="stretch")


# ====================================================================================================
# PAGE: Data & Coverage
# ====================================================================================================
def page_data_coverage():
    """Data & Coverage page."""
    setup_page("Data & Coverage", "Where the data comes from, how complete it is, how fresh it is - and analyse "
                                  "your own GTFS feed.", "📂")
    svc = require_service()
    man = svc.manifest

    st.subheader("Data sources")
    src = pd.DataFrame(man["sources"]).T.reset_index(names="key")
    src["rows pulled"] = src["key"].map({"ridership": man["raw_rows"].get("ridership"),
                                         "schedules": man["raw_rows"].get("tph"),
                                         "segment_speeds": man["raw_rows"].get("seg"),
                                         "route_speeds": man["raw_rows"].get("monthly"),
                                         "wait_assessment": man["raw_rows"].get("wait"),
                                         "routes": man["raw_rows"].get("routes"), "stops": man["raw_rows"].get("stops")})
    st.dataframe(src[["name", "id", "granularity", "role", "rows pulled", "url"]], hide_index=True, width="stretch",
                 column_config={"url": st.column_config.LinkColumn("link")})
    st.info(f"**Granularity: HOURLY.** Core table = boardings per route per clock hour "
            f"({man['route_hours']:,} route-hours, {man['routes']} routes, {man['data_start']} → {man['data_end']}). "
            "Daily values are sums of hours.")

    c1, c2 = st.columns([1, 1])
    with c1:
        st.subheader("Freshness")
        if st.button("🔄 Check data.ny.gov for newer data"):
            lt = latest_timestamp()
            if lt is None:
                st.warning("API not reachable (offline?).")
            else:
                st.write(f"Latest published hour: **{lt}** (New York) · our model data ends **{man['last_timestamp_local']}**")
                if lt > pd.Timestamp(man["last_timestamp_local"]):
                    st.warning("Newer data is available - run `python backend/main.py train` to retrain.")
                else:
                    st.success("Models are up to date.")
        st.write(f"Models built: **{man['built_at_ist']}** · checked {fmt_ist(now_ist())}")
        st.json(man["assumptions"], expanded=False)
    with c2:
        st.subheader("Route coverage map")
        chart(st, route_map(svc, dict(zip(svc.route_info["route_id"], svc.route_info["borough"])), height=360),
                        width="stretch")

    st.subheader("Completeness")
    h = svc.history
    cov = h.groupby(["route_id", pd.Grouper(key="date", freq="W")])["ridership"].apply(lambda s: (s > 0).mean()).reset_index()
    mat = cov.pivot(index="route_id", columns="date", values="ridership")
    chart(st, px.imshow(mat, aspect="auto", color_continuous_scale="Blues", height=900,
                              title="Share of hours with recorded boardings (route x week)"), width="stretch")
    b = svc.route_info.groupby(["borough", "route_type"]).size().reset_index(name="routes")
    chart(st, px.bar(b, x="borough", y="routes", color="route_type", title="Routes by borough and type"),
                    width="stretch")

    st.divider()
    st.subheader("📤 Analyse your own GTFS feed")
    st.caption("Upload any GTFS .zip (e.g. Lepton Software feeds for Delhi, Bengaluru, Mumbai, Hyderabad, Pune ...). "
               "Required: routes.txt, trips.txt, stop_times.txt, stops.txt; optional calendar.txt, frequencies.txt, shapes.txt.")
    up = st.file_uploader("GTFS zip", type="zip")
    if up:
        with st.spinner("Parsing GTFS and clustering routes ..."):
            try:
                res = analyse_gtfs(up.getvalue())
            except Exception as e:  # noqa: BLE001
                st.error(f"Could not parse feed: {e}")
                st.stop()
        p = res["profiles"]
        k = st.columns(4)
        k[0].metric("Routes", len(p)); k[1].metric("KMeans k", res["k"])
        k[2].metric("Silhouette", f"{res['silhouette']:.2f}"); k[3].metric("Overlapping pairs", len(res["overlap"]))
        st.json(res["tables"], expanded=False)
        chart(st, px.scatter(p, x="route_length_km", y="trips_per_day", color=p["kmeans_cluster"].astype(str),
                                   size="n_stops", hover_name="route_id", hover_data=["route_long_name", "flags"]
                                   if "route_long_name" in p else ["flags"],
                                   title="Uploaded routes - clusters"), width="stretch")
        s = res["stops"]
        chart(st, px.scatter_map(s, lat="latitude", lon="longitude", color="route_id", hover_name="stop_name",
                                       zoom=10, height=480, map_style=MAP_STYLE).update_layout(showlegend=False),
                        width="stretch")
        st.dataframe(p, hide_index=True, width="stretch")
        st.dataframe(res["overlap"], hide_index=True, width="stretch")


# ====================================================================================================
# PAGE: Pipeline & Architecture
# ====================================================================================================
def page_pipeline_architecture():
    """Pipeline & Architecture page."""
    setup_page("Pipeline & Architecture", "How RouteRanker is built - from raw open data to the dashboard and API.", "🧭")
    svc = require_service()
    figs = svc.metrics["figures"]

    st.subheader("System architecture")
    st.image(str(ROOT / figs["architecture"]), width="stretch")
    st.markdown(textwrap.dedent("""
    **Architecture style:** layered *modular monolith* with a shared service layer and two presentation channels.

    | Layer | Component | Responsibility |
    |---|---|---|
    | Data | `backend/main.py` §1-2 | configuration; SODA/SoQL pulls, server-side aggregation, monthly parquet cache, incremental refresh |
    | Processing | `backend/main.py` §3-5 | cleaning, feature engineering / KPIs, encoding, scaling, time split |
    | EDA | `eda/main.py` | all exploratory analysis -> `eda/figures`, `eda/eda_summary.json` |
    | ML | `backend/main.py` §6-7 | KMeans, DBSCAN, Random Forest, XGBoost (classifier + regressor) |
    | Service | `backend/main.py` §8-12 | optimisation, simulation, prediction, ranking, explanation, validation, GTFS analysis, training pipeline |
    | Backend API | `backend/main.py` §13-14 | FastAPI REST API + command-line interface |
    | Frontend | `frontend/main.py` | UI helpers + 11 Streamlit pages + navigation |
    """))
    st.subheader("ML pipeline")
    st.image(str(ROOT / figs["pipeline"]), width="stretch")
    st.subheader("Last pipeline run")
    t = pd.Series(svc.manifest["stage_seconds"]).reset_index()
    t.columns = ["stage", "seconds"]
    chart(st, px.bar(t, x="seconds", y="stage", orientation="h", title=f"Stage timings "
                           f"(total {svc.manifest['total_seconds'] / 60:.1f} min, built {svc.manifest['built_at_ist']})")
                    .update_layout(yaxis=dict(autorange="reversed")), width="stretch")
    st.subheader("Model figures")
    for k in ("k_selection", "clusters_pca", "confusion", "importance"):
        if k in figs:
            st.image(str(ROOT / figs[k]), width="stretch")


# ====================================================================================================
# PAGE: Ridership Insights
# ====================================================================================================
DOW_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@st.cache_data(show_spinner="Aggregating hourly ridership ...", max_entries=16)
def ridership_aggregates(start: str, end: str, boroughs: tuple, rtypes: tuple) -> dict:
    """Aggregate the hourly history for the selected period / boroughs / route types into chart-ready tables."""
    svc = get_service()
    ri = svc.route_info[["route_id", "borough", "route_type", "route_long_name"]]
    h = svc.history[["route_id", "date", "hour", "dow", "day_type", "is_holiday", "ridership", "transfers"]]
    keep = ri
    if boroughs:
        keep = keep[keep["borough"].isin(boroughs)]
    if rtypes:
        keep = keep[keep["route_type"].isin(rtypes)]
    h = h[h["route_id"].isin(keep["route_id"])]
    full = h  # all dates for the selection (used for year-over-year and holiday baselines)
    h = h[h["date"].between(pd.Timestamp(start), pd.Timestamp(end))]
    out = {}
    daily = h.groupby("date").agg(ridership=("ridership", "sum"), transfers=("transfers", "sum"),
                                  is_holiday=("is_holiday", "max"), dow=("dow", "first")).reset_index()
    daily["day"] = daily["dow"].map(dict(enumerate(DOW_NAMES)))
    daily["7-day average"] = daily["ridership"].rolling(7, min_periods=1).mean()
    out["daily"] = daily
    # same weekday 52 weeks earlier (year-over-year)
    fd = full.groupby("date")["ridership"].sum()
    daily["last_year"] = (daily["date"] - pd.Timedelta(days=364)).map(fd)
    out["yoy"] = daily.dropna(subset=["last_year"]).copy()
    m = h.assign(month=h["date"].dt.to_period("M").dt.to_timestamp()).groupby("month").agg(
        ridership=("ridership", "sum"), days=("date", "nunique")).reset_index()
    m["avg_daily"] = m["ridership"] / m["days"]
    m["mom_pct"] = m["avg_daily"].pct_change() * 100
    out["monthly"] = m
    n_days = h.groupby("day_type")["date"].nunique()
    hp = h.groupby(["day_type", "hour"])["ridership"].sum().reset_index()
    hp["avg_boardings"] = hp["ridership"] / hp["day_type"].map(n_days)
    out["hourly"] = hp
    hw = h.groupby(["dow", "hour"])["ridership"].sum() / h.groupby(["dow", "hour"])["date"].nunique()
    out["heat"] = hw.unstack("hour").rename(index=dict(enumerate(DOW_NAMES)))
    th = h.groupby("hour")[["transfers", "ridership"]].sum()
    out["transfer_hour"] = (th["transfers"] / th["ridership"].replace(0, pd.NA)).astype(float).reset_index(name="rate")
    hb = h.merge(keep[["route_id", "borough", "route_type"]], on="route_id")
    bm = hb.assign(month=hb["date"].dt.to_period("M").dt.to_timestamp()).groupby(["month", "borough"])["ridership"].sum()
    out["borough_month"] = bm.reset_index()
    out["borough"] = hb.groupby("borough")["ridership"].sum().sort_values().reset_index()
    out["rtype"] = hb.groupby("route_type")["ridership"].sum().reset_index()
    n_all = h["date"].nunique() or 1
    rt = hb.groupby(["route_id", "borough", "route_type"])["ridership"].sum().reset_index()
    rt["avg_daily"] = rt["ridership"] / n_all
    out["routes"] = rt.merge(keep[["route_id", "route_long_name"]], on="route_id").sort_values("ridership", ascending=False)
    # movers: last 28 days vs previous 28 days within the selection
    end_ts = h["date"].max()
    last = h[h["date"] > end_ts - pd.Timedelta(days=28)].groupby("route_id")["ridership"].sum()
    prev = h[(h["date"] <= end_ts - pd.Timedelta(days=28)) & (h["date"] > end_ts - pd.Timedelta(days=56))] \
        .groupby("route_id")["ridership"].sum()
    mv = pd.DataFrame({"last_28d": last, "prev_28d": prev}).dropna()
    mv = mv[mv["prev_28d"] > 28 * 200]  # ignore tiny routes (< 200 riders/day)
    mv["change_pct"] = (mv["last_28d"] / mv["prev_28d"] - 1) * 100
    out["movers"] = mv.reset_index()
    # holiday impact vs the average of the same weekday +/- 1 and 2 weeks (non-holidays)
    hol = daily[daily["is_holiday"] == 1]
    rows = []
    for _, r in hol.iterrows():
        refs = [fd.get(r["date"] + pd.Timedelta(days=7 * k)) for k in (-2, -1, 1, 2)]
        refs = [x for x in refs if x is not None and not pd.isna(x)]
        if refs:
            base = sum(refs) / len(refs)
            rows.append({"date": r["date"].date(), "day": r["day"], "ridership": r["ridership"],
                         "typical_same_weekday": base, "impact_pct": (r["ridership"] / base - 1) * 100})
    out["holidays"] = pd.DataFrame(rows)
    out["totals"] = {
        "boardings": float(h["ridership"].sum()), "days": int(n_all),
        "transfers": float(h["transfers"].sum()),
        "weekday_avg": float(daily.loc[daily["dow"] < 5, "ridership"].mean()) if (daily["dow"] < 5).any() else 0.0,
        "weekend_avg": float(daily.loc[daily["dow"] >= 5, "ridership"].mean()) if (daily["dow"] >= 5).any() else 0.0,
    }
    return out


@st.cache_data(show_spinner=False, max_entries=32)
def route_ridership(route_id: str, start: str, end: str) -> pd.DataFrame:
    """Hourly history of one route within the selected period."""
    h = get_service().history
    h = h[(h["route_id"] == route_id) & h["date"].between(pd.Timestamp(start), pd.Timestamp(end))]
    return h[["date", "hour", "dow", "day_type", "ridership", "transfers", "trips", "occupancy"]].copy()


def page_ridership_insights():
    """Ridership Insights page."""
    setup_page("Ridership Insights", "How many people ride, when, where and on which routes - trends, "
                                     "patterns, growth and holiday effects from the hourly MTA data.", "👥")
    svc = require_service()
    ri = svc.route_info

    c1, c2, c3 = st.columns([1.4, 1, 1])
    rng = c1.date_input("Period (network local dates)", value=(svc.data_start.date(), svc.data_end.date()),
                        min_value=svc.data_start.date(), max_value=svc.data_end.date())
    if not isinstance(rng, (list, tuple)) or len(rng) != 2:
        st.info("Select a start and an end date.")
        st.stop()
    boro = c2.multiselect("Borough", sorted(ri["borough"].unique()))
    rtype = c3.multiselect("Route type", sorted(ri["route_type"].unique()))
    start, end = str(rng[0]), str(rng[1])
    A = ridership_aggregates(start, end, tuple(sorted(boro)), tuple(sorted(rtype)))
    d, T = A["daily"], A["totals"]
    if d.empty:
        st.warning("No ridership for this selection.")
        st.stop()
    st.caption("Hourly MTA bus ridership (paid boardings). Hours are New York local time; "
               "IST is 10 h 30 min ahead in winter (9 h 30 min in summer).")

    hp = A["hourly"]
    wk = hp[hp["day_type"] == "Weekday"]
    peak = wk.loc[wk["avg_boardings"].idxmax()] if not wk.empty else hp.loc[hp["avg_boardings"].idxmax()]
    yoy = A["yoy"]
    yoy_pct = (yoy["ridership"].sum() / yoy["last_year"].sum() - 1) * 100 if not yoy.empty else None
    k = st.columns(6)
    k[0].metric("Total boardings", f"{T['boardings'] / 1e6:,.1f} M", help=f"{T['days']} days")
    k[1].metric("Avg per day", f"{T['boardings'] / T['days']:,.0f}")
    k[2].metric("Avg weekday", f"{T['weekday_avg']:,.0f}")
    k[3].metric("Avg weekend day", f"{T['weekend_avg']:,.0f}",
                f"{(T['weekend_avg'] / T['weekday_avg'] - 1) * 100:+.0f}% vs wkday" if T["weekday_avg"] else None)
    k[4].metric("Weekday peak hour", f"{int(peak['hour']):02d}:00", f"{peak['avg_boardings'] / 1000:,.0f}k/h",
                delta_color="off")
    k[5].metric("Year-over-year", f"{yoy_pct:+.1f}%" if yoy_pct is not None else "n/a",
                help="Same weekday 52 weeks earlier, over the dates where both years exist")

    # ---- key insights
    gap = d["ridership"] < 0.2 * d["ridership"].median()  # outages in the published data, not real quiet days
    dv = d[~gap]
    busiest = dv.loc[dv["ridership"].idxmax()]
    quietest = dv.loc[dv["ridership"].idxmin()]
    top = A["routes"].iloc[0]
    mv = A["movers"].sort_values("change_pct")
    dow_avg = dv.groupby("day")["ridership"].mean().reindex(DOW_NAMES).dropna()
    lines = [
        f"Busiest day: **{busiest['date']:%a %d %b %Y}** with **{busiest['ridership']:,.0f}** boardings; quietest: "
        f"**{quietest['date']:%a %d %b %Y}** ({quietest['ridership']:,.0f}).",
        f"Strongest weekday on average: **{dow_avg.idxmax()}** ({dow_avg.max():,.0f}/day); weakest: "
        f"**{dow_avg.idxmin()}** ({dow_avg.min():,.0f}/day).",
        f"Busiest route: **{top['route_id']} - {top['route_long_name']}** with **{top['avg_daily']:,.0f}** boardings/day "
        f"({top['ridership'] / T['boardings']:.1%} of the selection).",
        f"Transfers make up **{T['transfers'] / max(T['boardings'], 1):.1%}** of boardings.",
    ]
    if gap.any():
        lines.append(f"**{int(gap.sum())}** day(s) look like gaps in the published data (e.g. "
                     f"**{d.loc[gap, 'date'].iloc[0]:%d %b %Y}**, under 20% of a normal day) and are excluded "
                     f"from the busiest/quietest figures.")
    if len(mv) >= 2:
        lines.append(f"Fastest growing route (last 28 vs previous 28 days): **{mv.iloc[-1]['route_id']}** "
                     f"({mv.iloc[-1]['change_pct']:+.1f}%); largest decline: **{mv.iloc[0]['route_id']}** "
                     f"({mv.iloc[0]['change_pct']:+.1f}%).")
    if not A["holidays"].empty:
        hmin = A["holidays"].loc[A["holidays"]["impact_pct"].idxmin()]
        lines.append(f"Largest holiday dip: **{hmin['date']:%d %b %Y}** at **{hmin['impact_pct']:+.0f}%** vs a "
                     f"typical {hmin['day']}.")
    st.markdown("<div class='rr-insight'><b style='color:#0b3c5d'>💡 Key insights</b><ul>" +
                "".join(f"<li>{_md_bold(x)}</li>" for x in lines) + "</ul></div>", unsafe_allow_html=True)

    tabs = st.tabs(["📈 Trends", "🕒 Time patterns", "🗺️ Boroughs & route types", "🚌 Routes",
                    "🎉 Holidays", "🔎 Route drill-down"])
    with tabs[0]:
        st.subheader("Daily ridership trend")
        f = go.Figure()
        f.add_bar(x=d["date"], y=d["ridership"], name="Daily boardings", marker_color="#9fb3c8", opacity=.85)
        f.add_scatter(x=d["date"], y=d["7-day average"], name="7-day average", line=dict(color="#c58b2b", width=3))
        hol = d[d["is_holiday"] == 1]
        f.add_scatter(x=hol["date"], y=hol["ridership"], mode="markers", name="Public holiday",
                      marker=dict(color="#b3261e", size=10, symbol="star"))
        chart(st, f.update_layout(height=420, hovermode="x unified", legend=dict(orientation="h", y=1.08)),
              width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Monthly average per day")
            m = A["monthly"]
            fm = px.bar(m, x="month", y="avg_daily", text=m["mom_pct"].map(lambda v: "" if pd.isna(v) else f"{v:+.1f}%"),
                        color="avg_daily", color_continuous_scale="Blues", labels={"avg_daily": "boardings/day"})
            chart(st, fm.update_traces(textposition="outside").update_layout(height=380, coloraxis_showscale=False),
                  width="stretch")
        with c2:
            st.subheader("Year-over-year (same weekday, 52 weeks earlier)")
            if yoy.empty:
                st.info("No overlapping dates one year earlier for this period.")
            else:
                y = yoy.assign(this_year=yoy["ridership"].rolling(7, min_periods=1).mean(),
                               previous_year=yoy["last_year"].rolling(7, min_periods=1).mean())
                fy = px.line(y, x="date", y=["this_year", "previous_year"],
                             labels={"value": "boardings/day (7-day avg)", "variable": ""},
                             color_discrete_sequence=["#0b3c5d", "#9aa5b1"])
                chart(st, fy.update_layout(height=380, legend=dict(orientation="h", y=1.1)), width="stretch")
        st.subheader("Day-of-week distribution")
        chart(st, px.box(d, x="day", y="ridership", color="day", category_orders={"day": DOW_NAMES}, points="all")
              .update_layout(height=360, showlegend=False), width="stretch")
    with tabs[1]:
        st.subheader("Average hourly ridership by day type")
        fh = px.line(hp, x="hour", y="avg_boardings", color="day_type", markers=True,
                     color_discrete_map={"Weekday": "#0b3c5d", "Saturday": "#c58b2b", "Sunday": "#2a7f62"},
                     labels={"hour": "Hour (New York local)", "avg_boardings": "avg boardings"})
        chart(st, fh.update_layout(height=380, xaxis=dict(dtick=2)), width="stretch")
        st.subheader("Hour x weekday heatmap")
        chart(st, px.imshow(A["heat"], aspect="auto", color_continuous_scale="Blues",
                            labels=dict(x="Hour", y="", color="avg boardings")).update_layout(height=360),
              width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Calendar heatmap")
            cal = d.assign(week=d["date"] - pd.to_timedelta(d["dow"], unit="D"))
            pv = cal.pivot_table(index="day", columns="week", values="ridership").reindex(DOW_NAMES)
            chart(st, px.imshow(pv, aspect="auto", color_continuous_scale="Blues",
                                labels=dict(x="Week starting", y="", color="boardings")).update_layout(height=340),
                  width="stretch")
        with c2:
            st.subheader("Transfer share by hour")
            chart(st, px.area(A["transfer_hour"], x="hour", y="rate", labels={"rate": "transfers / boardings"},
                              color_discrete_sequence=["#5b6c8f"]).update_layout(height=340, yaxis_tickformat=".0%"),
                  width="stretch")
    with tabs[2]:
        c1, c2 = st.columns([1.5, 1])
        with c1:
            st.subheader("Monthly ridership by borough")
            chart(st, px.area(A["borough_month"], x="month", y="ridership", color="borough")
                  .update_layout(height=420), width="stretch")
        with c2:
            st.subheader("Share by route type")
            chart(st, px.pie(A["rtype"], names="route_type", values="ridership", hole=.55)
                  .update_traces(textposition="inside", textinfo="percent+label")
                  .update_layout(height=420, uniformtext_minsize=10, uniformtext_mode="hide"), width="stretch")
        st.subheader("Total boardings by borough")
        chart(st, px.bar(A["borough"], x="ridership", y="borough", orientation="h", color="ridership",
                         color_continuous_scale="Blues").update_layout(height=380, coloraxis_showscale=False),
              width="stretch")
    with tabs[3]:
        n = st.slider("Number of routes", 5, 40, 15, key="ri_n")
        rt = A["routes"]
        c1, c2 = st.columns(2)
        with c1:
            st.subheader(f"Top {n} routes by boardings/day")
            chart(st, px.bar(rt.head(n), x="avg_daily", y="route_id", orientation="h", color="borough",
                             hover_data=["route_long_name", "route_type"])
                  .update_layout(height=520, yaxis=dict(autorange="reversed")), width="stretch")
        with c2:
            st.subheader("Biggest movers (last 28 vs previous 28 days)")
            mvs = pd.concat([mv.head(n // 2), mv.tail(n - n // 2)]).drop_duplicates("route_id")
            fmv = px.bar(mvs, x="change_pct", y="route_id", orientation="h",
                         color=mvs["change_pct"] > 0, color_discrete_map={True: "#2a7f62", False: "#b3261e"},
                         labels={"change_pct": "% change", "color": "growing"})
            chart(st, fmv.update_layout(height=520, showlegend=False), width="stretch")
        st.subheader("Ridership treemap (borough → route)")
        chart(st, px.treemap(rt, path=["borough", "route_id"], values="ridership", color="avg_daily",
                             color_continuous_scale="Blues").update_layout(height=520, margin=dict(t=30, l=0, r=0, b=0)),
              width="stretch")
        st.dataframe(rt.head(60), hide_index=True, width="stretch",
                     column_config={"ridership": st.column_config.NumberColumn("boardings", format="%d"),
                                    "avg_daily": st.column_config.ProgressColumn(
                                        "boardings/day", format="%d", min_value=0, max_value=float(rt["avg_daily"].max()))})
    with tabs[4]:
        st.subheader("Holiday impact vs a typical same weekday")
        hd = A["holidays"]
        if hd.empty:
            st.info("No public holidays in the selected period.")
        else:
            fh = px.bar(hd, x=hd["date"].astype(str), y="impact_pct", color="impact_pct",
                        color_continuous_scale="RdYlGn", range_color=[-60, 20], hover_data=["day", "ridership",
                                                                                           "typical_same_weekday"],
                        labels={"x": "holiday", "impact_pct": "% vs typical"})
            chart(st, fh.update_layout(height=400), width="stretch")
            st.dataframe(hd, hide_index=True, width="stretch",
                         column_config={"ridership": st.column_config.NumberColumn(format="%d"),
                                        "typical_same_weekday": st.column_config.NumberColumn(format="%d"),
                                        "impact_pct": st.column_config.NumberColumn("% impact", format="%.1f")})
    with tabs[5]:
        rid = st.selectbox("Route", A["routes"]["route_id"], format_func=svc.route_label, key="ri_route")
        r = route_ridership(rid, start, end)
        rd = r.groupby("date")["ridership"].sum().reset_index()
        share = rd["ridership"].sum() / max(T["boardings"], 1)
        k = st.columns(4)
        k[0].metric("Boardings", f"{rd['ridership'].sum():,.0f}")
        k[1].metric("Avg per day", f"{rd['ridership'].mean():,.0f}")
        k[2].metric("Share of selection", f"{share:.2%}")
        k[3].metric("Mean occupancy", f"{r['occupancy'].mean():.2f}")
        st.subheader(f"{rid}: daily ridership")
        rd["7-day average"] = rd["ridership"].rolling(7, min_periods=1).mean()
        chart(st, px.line(rd, x="date", y=["ridership", "7-day average"],
                          color_discrete_sequence=["#9fb3c8", "#c58b2b"]).update_layout(height=360), width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Hourly profile by day type")
            rp = r.groupby(["day_type", "hour"])["ridership"].mean().reset_index()
            chart(st, px.line(rp, x="hour", y="ridership", color="day_type", markers=True,
                              color_discrete_map={"Weekday": "#0b3c5d", "Saturday": "#c58b2b", "Sunday": "#2a7f62"})
                  .update_layout(height=360), width="stretch")
        with c2:
            st.subheader("Average day of week")
            rw = r.groupby(["date", "dow"])["ridership"].sum().reset_index().groupby("dow")["ridership"].mean()
            rw.index = rw.index.map(dict(enumerate(DOW_NAMES)))
            chart(st, px.bar(rw.reset_index(), x="dow", y="ridership", color="ridership",
                             color_continuous_scale="Blues").update_layout(height=360, coloraxis_showscale=False),
                  width="stretch")


def _md_bold(text: str) -> str:
    """Convert **bold** markdown to <b> tags for use inside raw HTML blocks."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)


# ====================================================================================================
# APP ENTRY POINT - navigation
# ====================================================================================================
def run_app() -> None:
    """Configure the page, build the grouped navigation and run the selected page."""
    st.set_page_config(page_title="RouteRanker · AI Transit Route Optimisation", page_icon="🚌", layout="wide",
                       initial_sidebar_state="expanded")
    pages = {
        "Overview": [
            st.Page(page_network_overview, title="Network Overview", icon=":material/map:", url_path="network_overview", default=True),
            st.Page(page_best_route, title="Best Route Today (Live)", icon=":material/emoji_events:", url_path="best_route")
        ],
        "Analysis": [
            st.Page(page_ridership_insights, title="Ridership Insights", icon=":material/groups:", url_path="ridership_insights"),
            st.Page(page_productivity_ranking, title="Productivity Ranking", icon=":material/leaderboard:", url_path="productivity_ranking"),
            st.Page(page_route_comparison, title="Route Comparison", icon=":material/compare_arrows:", url_path="route_comparison"),
            st.Page(page_historical_replay, title="Historical Replay", icon=":material/history:", url_path="historical_replay"),
            st.Page(page_eda_insights, title="EDA Insights", icon=":material/insights:", url_path="eda_insights")
        ],
        "Optimisation": [
            st.Page(page_scenario_simulator, title="Scenario Simulator", icon=":material/science:", url_path="scenario_simulator"),
            st.Page(page_recommendations, title="Optimisation Actions", icon=":material/tune:", url_path="recommendations")
        ],
        "Models & Data": [
            st.Page(page_model_performance, title="Model Performance", icon=":material/model_training:", url_path="model_performance"),
            st.Page(page_data_coverage, title="Data & Coverage", icon=":material/database:", url_path="data_coverage"),
            st.Page(page_pipeline_architecture, title="Pipeline & Architecture", icon=":material/account_tree:", url_path="pipeline_architecture")
        ]
    }
    nav = st.navigation(pages)
    st.sidebar.markdown("### 🚌 RouteRanker")
    st.sidebar.caption("AI-powered public transit route optimisation")
    ist_clock_sidebar()
    nav.run()


if __name__ == "__main__":
    run_app()
