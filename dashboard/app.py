"""popsim dashboard: live IPU progress, fit diagnostics, maps, synthetic population.

    streamlit run dashboard/app.py                     # reads $POPSIM_DATA_DIR/runs (default ./data/runs)
    # on a server, then from your laptop:  ssh -L 8501:localhost:8501 <server>  -> http://localhost:8501
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from popsim import paths
from popsim.labels import column_label, table_label

st.set_page_config(page_title="popsim", layout="wide")

# --------------------------------------------------------------------------- palette (dataviz reference, validated)
DARK = getattr(getattr(st.context, "theme", None), "type", "light") == "dark"
C = {  # categorical slots 1-2: synthetic vs ACS target
    "synthetic": "#3987e5" if DARK else "#2a78d6",
    "target": "#d95926" if DARK else "#eb6834",
    "muted": "#6b6a66" if DARK else "#b8b7b1",
    "grid": "#383835" if DARK else "#e7e6e2",
}
SEQ = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]  # one hue, light -> dark
if DARK:  # low values recede toward the surface in both modes
    SEQ = SEQ[::-1]
DIV = ["#1c5cab", "#6da7ec", "#f0efec" if not DARK else "#383835", "#ec8a89", "#b93030"]  # blue <-> gray <-> red
STATUS = {"done": ("#0ca30c", "✓"), "done (resumed)": ("#0ca30c", "✓"), "running": ("#fab219", "◷"),
          "queued": (C["muted"], "·"), "failed": ("#d03b3b", "✕")}
LEVEL_NAME = {"bg": "Block group", "tract": "Tract"}
NYC_CENTER = {"lat": 40.7128, "lon": -73.95}


def style(fig: go.Figure, height=380) -> go.Figure:
    # title pinned to the top of the figure, legend in its own row between title and plot
    fig.update_layout(height=height, margin=dict(l=8, r=8, t=78, b=8), legend_title_text="",
                      title=dict(y=0.985, yref="container", yanchor="top", x=0.01, xanchor="left"),
                      legend=dict(orientation="h", yanchor="bottom", y=1.01, x=0), hovermode="closest")
    fig.update_xaxes(gridcolor=C["grid"], zeroline=False)
    fig.update_yaxes(gridcolor=C["grid"], zeroline=False)
    return fig


# --------------------------------------------------------------------------- data access

def run_dirs() -> list[Path]:
    d = paths.runs()
    return sorted((p for p in d.glob("*") if (p / "progress.json").exists()),
                  key=lambda p: (p / "progress.json").stat().st_mtime, reverse=True) if d.exists() else []


def read_progress(run: Path) -> dict:
    try:
        return json.loads((run / "progress.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {}


@st.cache_data(show_spinner="Loading fit tables…")
def load_fit(run: str, stamp: float) -> pd.DataFrame:
    """fit.parquet when finished, else whatever PUMAs have landed so far. `stamp` busts the cache."""
    r = Path(run)
    if (r / "fit.parquet").exists():
        return pd.read_parquet(r / "fit.parquet")
    parts = sorted((r / "pumas").glob("*.fit.parquet"))
    return pd.concat([pd.read_parquet(p) for p in parts], ignore_index=True) if parts else pd.DataFrame()


def fit_stamp(run: Path) -> float:
    files = [run / "fit.parquet", *(run / "pumas").glob("*.fit.parquet")]
    return max((f.stat().st_mtime for f in files if f.exists()), default=0.0)


@st.cache_data(show_spinner="Loading boundaries…")
def geometry(level: str) -> dict:
    import geopandas as gpd

    g = gpd.read_file(f"zip://{paths.tiger('bg' if level == 'bg' else 'tract')}")
    g = g[g.COUNTYFP.isin(paths.NYC_COUNTIES) & (g.ALAND > 0)].to_crs(4326)  # drop water-only zones
    g["geometry"] = g.geometry.simplify(0.00005, preserve_topology=True)
    return json.loads(g[["GEOID", "geometry"]].to_json())


@st.cache_data(show_spinner="Loading synthetic population…")
def load_synth(run: str, which: str, cols: tuple[str, ...]) -> pd.DataFrame:
    return pd.read_parquet(Path(run) / f"{which}.parquet", columns=list(cols))


def metrics(fit: pd.DataFrame) -> pd.DataFrame:
    f = fit.assign(err=(fit.synthetic - fit.target).abs(),
                   in_moe=np.where(fit.moe.notna(), ((fit.synthetic - fit.target).abs() <= fit.moe), np.nan))
    g = f.groupby(["role", "level", "table"])
    return pd.DataFrame({
        "ACS total": g.target.sum(), "Synthetic total": g.synthetic.sum(),
        "TAE %": 100 * g.err.sum() / g.target.sum().clip(lower=1),
        "Cells within ACS 90% MOE %": 100 * g.in_moe.mean(),
        "Cells": g.size(),
    }).reset_index()


def fmt_secs(s) -> str:
    if s is None or (isinstance(s, float) and np.isnan(s)):
        return "–"
    s = int(s)
    return f"{s // 3600}h {s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m {s % 60:02d}s"


# --------------------------------------------------------------------------- sidebar

st.sidebar.title("popsim")
runs = run_dirs()
if not runs:
    st.info(f"No runs yet in `{paths.runs()}`. Start one with `python -m popsim.run --run-id baseline`.")
    st.stop()
run = st.sidebar.selectbox("Run", runs, format_func=lambda p: p.name)
prog = read_progress(run)
live = prog.get("status") in ("preparing", "running")
auto = st.sidebar.toggle("Auto-refresh", value=live, help="Re-read progress every few seconds while a run is going")
every = st.sidebar.select_slider("Every", [2, 5, 10, 30], value=5, format_func=lambda s: f"{s}s", disabled=not auto)
st.sidebar.caption(f"Data: `{paths.data_dir()}`")
boro = st.sidebar.selectbox("Borough", ["All NYC", *paths.BOROUGHS.values()])
boro_code = {v: k for k, v in paths.BOROUGHS.items()}.get(boro)


def in_boro(geoids: pd.Series) -> pd.Series:
    return geoids.str[2:5] == boro_code if boro_code else pd.Series(True, index=geoids.index)


tab_prog, tab_fit, tab_map, tab_pop = st.tabs(["Progress", "Fit", "Map", "Population"])

# --------------------------------------------------------------------------- progress (live)

with tab_prog:
    @st.fragment(run_every=every if auto else None)
    def progress_panel():
        p = read_progress(run)
        pumas = pd.DataFrame.from_dict(p.get("pumas", {}), orient="index")
        n_done = int(pumas.status.str.startswith("done").sum()) if len(pumas) else 0
        status = p.get("status", "?")
        icon = {"done": "✓", "running": "◷", "preparing": "◷", "failed": "✕"}.get(status, "")
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Status", f"{icon} {status}", p.get("stage", ""), delta_color="off")
        c2.metric("PUMAs done", f"{n_done} / {len(pumas)}")
        c3.metric("Tracts done", f"{p.get('tracts_done', 0):,} / {p.get('tracts_total', 0):,}")
        started = pd.Timestamp(p["started"]) if "started" in p else None
        el = p.get("seconds") or ((pd.Timestamp.now(tz="UTC") - started).total_seconds() if started is not None else None)
        c4.metric("Elapsed", fmt_secs(el))
        c5.metric("ETA", "–" if status != "running" else fmt_secs(p.get("eta_seconds")))
        if p.get("tracts_total"):
            st.progress(min(p.get("tracts_done", 0) / p["tracts_total"], 1.0))
        if status == "failed":
            st.error(f"Run failed: {p.get('error')}  — see `{run / 'run.log'}`")
        if not len(pumas):
            return

        left, right = st.columns([3, 2])
        with left:
            t = pumas.reset_index(names="PUMA")
            t["Status"] = t.status.map(lambda s: f"{STATUS.get(s, ('', ''))[1]} {s}")
            for c in ("tae_tract_weighted", "tae_bg_weighted"):
                if c in t:
                    t[c] = 100 * t[c]
            show = {"PUMA": "PUMA", "Status": "Status", "borough": "Borough", "tracts": "Tracts", "bgs": "BGs",
                    "units": "Seed units", "iterations": "Iters", "tae_tract_weighted": "TAE tract %",
                    "tae_bg_weighted": "TAE BG %", "seconds": "Secs"}
            t = t[[c for c in show if c in t]].rename(columns=show)
            st.dataframe(t, hide_index=True, width="stretch", height=420,
                         column_config={"TAE tract %": st.column_config.NumberColumn(format="%.2f"),
                                        "TAE BG %": st.column_config.NumberColumn(format="%.2f")})
        with right:
            hist = {k: v.get("history") for k, v in p["pumas"].items() if v.get("history")}
            if hist:
                pick = st.selectbox("Highlight PUMA", sorted(hist), key="hl")
                fig = go.Figure()
                for k, h in hist.items():
                    if k != pick:
                        fig.add_scatter(y=np.array(h) * 100, mode="lines", line=dict(color=C["muted"], width=1),
                                        name=k, showlegend=False, hovertemplate=f"PUMA {k}<br>sweep %{{x}}: %{{y:.2f}}%<extra></extra>")
                fig.add_scatter(y=np.array(hist[pick]) * 100, mode="lines", line=dict(color=C["synthetic"], width=2),
                                name=f"PUMA {pick}", hovertemplate="sweep %{x}: %{y:.2f}%<extra></extra>")
                fig.update_layout(title="Convergence (last 100 sweeps, total abs error %)", yaxis_type="log",
                                  xaxis_title="sweep", yaxis_title="TAE %")
                st.plotly_chart(style(fig, 420), width="stretch")
            else:
                st.caption("Convergence curves appear as PUMAs finish.")
        log = run / "run.log"
        if log.exists():
            with st.expander("run.log (tail)"):
                st.code("".join(log.read_text().splitlines(keepends=True)[-40:]) or "(empty)")

    progress_panel()

# --------------------------------------------------------------------------- fit

fit = load_fit(str(run), fit_stamp(run))

with tab_fit:
    if fit.empty:
        st.info("Fit tables appear as soon as the first PUMA finishes.")
    else:
        f = fit[in_boro(fit.geoid)]
        st.caption(f"{f.puma.nunique()} PUMAs · {boro} · TAE = Σ|synthetic − ACS| / Σ ACS over all zones × categories")
        m = metrics(f)
        c1, c2 = st.columns(2)
        with c1:
            mm = m[m.role == "control"].copy()
            mm["Level"] = mm.level.map(LEVEL_NAME)
            mm["Table"] = mm.table.map(table_label)
            order = mm[mm.level == "tract"].sort_values("TAE %").Table.tolist()
            fig = px.bar(mm, y="Table", x="TAE %", color="Level", barmode="group", orientation="h",
                         category_orders={"Table": order, "Level": ["Tract", "Block group"]},
                         color_discrete_map={"Tract": C["synthetic"], "Block group": C["target"]},
                         hover_data={"Cells within ACS 90% MOE %": ":.1f", "TAE %": ":.2f"})
            fig.update_traces(marker_line_width=0)
            fig.update_layout(title="Control fit by table (lower is better)", yaxis_title="", bargap=0.25)
            st.plotly_chart(style(fig, 520), width="stretch")
        with c2:
            show = m.copy()
            show["level"] = show.level.map(LEVEL_NAME)
            show.insert(show.columns.get_loc("table") + 1, "name", show.table.map(lambda t: table_label(t).split(" · ", 1)[-1]))
            st.dataframe(show.round(2), hide_index=True, width="stretch", height=520,
                         column_config={"Cells within ACS 90% MOE %": st.column_config.NumberColumn(format="%.1f"),
                                        "ACS total": st.column_config.NumberColumn(format="localized"),
                                        "Synthetic total": st.column_config.NumberColumn(format="localized")})

        st.subheader("Inspect a table")
        c1, c2, c3 = st.columns(3)
        tables = sorted(f.table.unique())
        table = c1.selectbox("Table", tables, index=tables.index("B01001") if "B01001" in tables else 0, format_func=table_label)
        levels = sorted(f[f.table == table].level.unique(), key=["tract", "bg"].index)
        level = c2.radio("Level", levels, format_func=LEVEL_NAME.get, horizontal=True)
        d = f[(f.table == table) & (f.level == level)]
        role = d.role.iloc[0]
        c3.markdown(f"**Role:** {'validation only (not fitted)' if role == 'validation' else 'IPU control'}")

        c1, c2 = st.columns(2)
        with c1:
            agg = d.groupby("column")[["target", "synthetic"]].sum().reindex(d.column.unique())
            agg.index = [column_label(c) for c in agg.index]
            long = agg.reset_index(names="category").melt("category", var_name="series", value_name="count")
            long["series"] = long.series.map({"target": "ACS", "synthetic": "Synthetic"})
            fig = px.bar(long, x="category", y="count", color="series", barmode="group",
                         color_discrete_map={"ACS": C["target"], "Synthetic": C["synthetic"]})
            fig.update_traces(marker_line_width=0)
            fig.update_layout(title=f"{table_label(table)}: totals by category", xaxis_title="", yaxis_title="", bargap=0.2)
            st.plotly_chart(style(fig), width="stretch")
        with c2:
            dd = d.assign(category=d.column.map(column_label))
            lim = float(max(dd.target.max(), dd.synthetic.max(), 1))
            fig = px.scatter(dd, x="target", y="synthetic", hover_data={"geoid": True, "category": True, "moe": ":.0f"},
                             opacity=0.45, color_discrete_sequence=[C["synthetic"]])
            fig.update_traces(marker=dict(size=8, line=dict(width=0)))
            fig.add_scatter(x=[0, lim], y=[0, lim], mode="lines", line=dict(color=C["muted"], width=2, dash="dot"),
                            name="synthetic = ACS", hoverinfo="skip")
            fig.update_layout(title=f"{table_label(table)}: every {LEVEL_NAME[level].lower()} × category cell",
                              xaxis_title="ACS estimate", yaxis_title="Synthetic")
            st.plotly_chart(style(fig), width="stretch")

# --------------------------------------------------------------------------- map

with tab_map:
    if fit.empty:
        st.info("Maps appear once PUMAs finish.")
    else:
        c1, c2, c3 = st.columns(3)
        level = c1.radio("Geography", ["bg", "tract"], format_func=LEVEL_NAME.get, horizontal=True, key="maplevel")
        what = c2.selectbox("Show", ["Synthetic population", "Synthetic households", "Fit error (TAE %) across controls",
                                     "Category share (synthetic)", "Category share: synthetic − ACS (pp)"])
        f = fit[(fit.level == level) & in_boro(fit.geoid)]
        need_cat = what.startswith("Category")
        if need_cat:
            tbl = c3.selectbox("Table", sorted(f.table.unique()), key="maptable", format_func=table_label)
            col = c3.selectbox("Category", [c for c in f[f.table == tbl].column.unique()], format_func=column_label)
        if what == "Synthetic population":
            v = f[f.table == "B01001"].groupby("geoid").synthetic.sum()
            scale, label = SEQ, "persons"
        elif what == "Synthetic households":
            v = f[f.table == "B11016"].groupby("geoid").synthetic.sum()
            scale, label = SEQ, "households"
        elif what.startswith("Fit error"):
            g = f[f.role == "control"].assign(err=(f.synthetic - f.target).abs()).groupby("geoid")
            v = (100 * g.err.sum() / g.target.sum().clip(lower=1)).where(g.target.sum() > 0)
            scale, label = SEQ, "TAE %"
        else:
            t = f[f.table == tbl]
            tot = t.groupby("geoid")[["synthetic", "target"]].sum()
            c = t[t.column == col].set_index("geoid")[["synthetic", "target"]]
            share_s = 100 * c.synthetic / tot.synthetic.where(tot.synthetic > 0)
            if what == "Category share (synthetic)":
                v, scale, label = share_s, SEQ, f"% {column_label(col)}"
            else:
                v = share_s - 100 * c.target / tot.target.where(tot.target > 0)
                scale, label = DIV, f"{column_label(col)}<br>pp, synthetic − ACS"
        df = v.rename("value").reset_index()
        rng = None
        if scale is DIV:
            lim = float(np.nanpercentile(np.abs(df.value), 98)) or 1.0
            rng = (-lim, lim)
        elif df.value.notna().any():
            rng = (0, float(np.nanpercentile(df.value, 98)))
        fig = px.choropleth_map(df, geojson=geometry(level), locations="geoid", featureidkey="properties.GEOID",
                                color="value", color_continuous_scale=scale, range_color=rng,
                                map_style="carto-darkmatter" if DARK else "carto-positron",
                                center=NYC_CENTER, zoom=9.4, opacity=0.8, labels={"value": label})
        fig.update_traces(marker_line_width=0.2)
        fig.update_layout(height=680, margin=dict(l=0, r=0, t=0, b=0))
        st.plotly_chart(fig, width="stretch")
        st.caption(f"{len(df):,} {LEVEL_NAME[level].lower()}s · colour range clipped at the 98th percentile · "
                   "TIGER 2024 boundaries, water-only zones hidden")

# --------------------------------------------------------------------------- population

with tab_pop:
    if not (run / "households.parquet").exists():
        st.info("The synthetic population is written when the run finishes (stage: assemble).")
    else:
        hh = load_synth(str(run), "households", ("hh_id", "bg", "county", "is_gq", "NP", "TEN", "VEH", "HINC", "n_workers"))
        pp = load_synth(str(run), "persons", ("hh_id", "bg", "AGEP", "SEX", "ESR", "JWTRNS", "SCHL"))
        if boro_code:
            hh, pp = hh[hh.county == boro_code], pp[pp.bg.str[2:5] == boro_code]
        h = hh[~hh.is_gq]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Persons", f"{len(pp):,}")
        c2.metric("Households", f"{len(h):,}")
        c3.metric("GQ persons", f"{int(hh.is_gq.sum()):,}")
        c4.metric("Mean household size", f"{h.NP.mean():.2f}")

        c1, c2 = st.columns(2)
        with c1:
            bins = list(range(0, 90, 5)) + [120]
            lab = [f"{b}–{b + 4}" for b in bins[:-2]] + ["85+"]
            a = pd.cut(pp.AGEP, bins, right=False, labels=lab)
            pyr = pd.crosstab(a, pp.SEX.map({1: "Male", 2: "Female"}))
            fig = go.Figure()
            fig.add_bar(y=pyr.index.astype(str), x=-pyr["Male"], orientation="h", name="Male",
                        marker_color=C["synthetic"], customdata=pyr["Male"], hovertemplate="%{y}: %{customdata:,}<extra>Male</extra>")
            fig.add_bar(y=pyr.index.astype(str), x=pyr["Female"], orientation="h", name="Female",
                        marker_color=C["target"], hovertemplate="%{y}: %{x:,}<extra>Female</extra>")
            mx = float(pyr.values.max())
            fig.update_layout(barmode="overlay", bargap=0.15, title="Age pyramid (synthetic persons)",
                              xaxis=dict(tickvals=[-mx, -mx / 2, 0, mx / 2, mx],
                                         ticktext=[f"{mx:,.0f}", f"{mx / 2:,.0f}", "0", f"{mx / 2:,.0f}", f"{mx:,.0f}"]))
            st.plotly_chart(style(fig, 460), width="stretch")
        with c2:
            inc = pd.cut(h.HINC, [-np.inf, 25e3, 50e3, 75e3, 100e3, 150e3, 200e3, np.inf],
                         labels=["<25k", "25–50k", "50–75k", "75–100k", "100–150k", "150–200k", "200k+"])
            ten = h.TEN.map({1: "Owner", 2: "Owner", 3: "Renter", 4: "Renter"})
            ct = pd.crosstab(inc, ten).reset_index().melt("HINC", var_name="Tenure", value_name="households")
            fig = px.bar(ct, x="HINC", y="households", color="Tenure", barmode="group",
                         color_discrete_map={"Renter": C["synthetic"], "Owner": C["target"]})
            fig.update_traces(marker_line_width=0)
            fig.update_layout(title="Household income by tenure (2024 $)", xaxis_title="", yaxis_title="", bargap=0.2)
            st.plotly_chart(style(fig, 460), width="stretch")

        with st.expander("Sample households"):
            st.dataframe(hh.sample(min(200, len(hh)), random_state=0), hide_index=True, width="stretch")

if auto and not live:
    st.sidebar.caption("Run finished — auto-refresh only updates the Progress tab.")
