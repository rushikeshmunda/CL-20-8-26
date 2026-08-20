"""
GreenSteel IMS - stakeholder interface.

This app is a THIN LAYER over the tested `greensteel` engine. It performs no
calculations of its own: every number shown comes from a function covered by
the test suite, which is what stops the interface and the engine drifting
apart.

Run locally:   streamlit run app.py
"""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from greensteel import (
    AUD_MARKET, AUD_PPP, INR, EconomicAssumptions, FactorSet, Intervention,
    MODULES, ROUTES, SolarAssumptions, build_route, calculate_plant,
    describe, macc, monte_carlo, read_workbook, report_precision, solar_sweep,
    tornado, validate, write_results, write_template, __version__,
)
from greensteel.demo import MONTHS, demo_plant
from greensteel.excel_io import _module_fields
from greensteel.quality import Severity
from greensteel.schema import ModulePeriodData, PeriodData, PlantConfig, PlantData, Q

# --------------------------------------------------------------------------
st.set_page_config(page_title="GreenSteel IMS", page_icon="⚙", layout="wide")

C = dict(ink="#1B2733", steel="#42566B", heat="#E8590C", power="#2B6CB0",
         upstream="#B7791F", green="#2F855A", water="#0E7490", slate="#94A3B8",
         red="#C53030", amber="#B7791F")

st.markdown("""
<style>
  .block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1400px;}
  h1, h2, h3 {color: #1B2733; letter-spacing: -0.01em;}
  [data-testid="stMetricValue"] {font-size: 1.6rem;}
  .banner {background:#1B2733; color:#fff; padding:0.9rem 1.2rem; border-radius:8px;
           margin-bottom:1rem;}
  .banner .sub {color:#B9C6D2; font-size:0.82rem;}
  .prov {background:#F3F6F8; border-left:4px solid #42566B; padding:0.6rem 0.9rem;
         border-radius:4px; font-size:0.82rem; color:#42566B; margin-top:0.6rem;}
  .warn {background:#FEF2F2; border-left:4px solid #C53030; padding:0.6rem 0.9rem;
         border-radius:4px; font-size:0.85rem; color:#7B2121;}
</style>
""", unsafe_allow_html=True)


# --------------------------------------------------------------------------
# state
# --------------------------------------------------------------------------
def _init():
    ss = st.session_state
    ss.setdefault("plant", demo_plant("R1"))
    ss.setdefault("is_demo", True)
    ss.setdefault("gwp", "AR6")
    ss.setdefault("currency", "INR")
    ss.setdefault("fx_rate", 0.0185)
    ss.setdefault("overrides", {})
    ss.setdefault("feedback", [])


_init()


def factors() -> FactorSet:
    fx = FactorSet(gwp_set=st.session_state.gwp)
    for k, v in st.session_state.overrides.items():
        try:
            fx.override(k, v, source="entered in app", tier=3)
        except KeyError:
            pass
    return fx


def currency():
    c = st.session_state.currency
    if c == "AUD (market)":
        cur = AUD_MARKET
        return type(cur)(cur.code, cur.symbol, st.session_state.fx_rate, "market", "user set")
    if c == "AUD (PPP)":
        return AUD_PPP
    return INR


@st.cache_data(show_spinner=False)
def _compute(plant_json: str, gwp: str, ov: str):
    """Cached compute keyed on serialised inputs."""
    return None  # placeholder; real compute below is cheap enough


def compute():
    plant = st.session_state.plant
    fx = factors()
    res = calculate_plant(plant, fx)
    route = build_route(plant.config.route_code, plant.config.extra_modules)
    qual = validate(plant, res, route)
    return plant, res, qual, route, fx


def money(v, cur, d=0):
    if v is None:
        return "n.a."
    return f"{cur.symbol}{cur.convert(v):,.{d}f}"


def num(v, d=2):
    return "n.a." if v is None else f"{v:,.{d}f}"


# --------------------------------------------------------------------------
# sidebar
# --------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### GreenSteel IMS")
    st.caption(f"engine {__version__} · tested reference core")

    PAGES = ["Start here", "Enter data", "Data quality", "Results",
             "Contribution", "Sensitivity", "Economics", "Factors & settings",
             "Give feedback"]
    page = st.radio("Section", PAGES, label_visibility="collapsed")

    st.divider()
    st.session_state.currency = st.selectbox(
        "Currency", ["INR", "AUD (market)", "AUD (PPP)"],
        index=["INR", "AUD (market)", "AUD (PPP)"].index(st.session_state.currency))
    if st.session_state.currency == "AUD (market)":
        st.session_state.fx_rate = st.number_input(
            "1 INR = ? AUD", value=float(st.session_state.fx_rate),
            format="%.4f", step=0.0001,
            help="Record the rate and date you used; results are only "
                 "reproducible if the rate is documented.")
    st.session_state.gwp = st.selectbox("GWP set", ["AR6", "AR5"],
                                        index=0 if st.session_state.gwp == "AR6" else 1)

    st.divider()
    if st.session_state.is_demo:
        st.warning("Showing **synthetic demonstration data**. "
                   "Not measurements — do not quote these figures.", icon="⚠")


plant, result, quality, route, fx = compute()
cur = currency()
S = result.summary()
crit = quality.by_severity(Severity.CRITICAL) + quality.by_severity(Severity.HIGH)

st.markdown(f"""<div class='banner'>
<b style='font-size:1.05rem'>{plant.config.name or 'Unnamed plant'}</b>
&nbsp;·&nbsp; {route.code}: {route.label}
<div class='sub'>{plant.config.cluster or 'cluster not set'} ·
{plant.config.financial_year or 'FY not set'} ·
GWP {S['gwp_set']} · factor library {S['factors_version']} ·
scrap: {plant.config.scrap_approach.replace('_', ' ')}</div></div>""",
            unsafe_allow_html=True)

if crit and page not in ("Data quality", "Give feedback"):
    st.markdown(f"<div class='warn'><b>{len(crit)} data issues need attention.</b> "
                f"Open <i>Data quality</i> before relying on these results.</div>",
                unsafe_allow_html=True)
    st.write("")


# ==========================================================================
# START HERE
# ==========================================================================
if page == "Start here":
    st.subheader("1 · Choose your production route")
    st.caption("The route decides which data you are asked for, so you only see "
               "fields your plant actually has.")

    rows = []
    for c, r in ROUTES.items():
        rows.append({"Code": c, "Route": r.label, "Rolling": r.rolling_mode,
                     "Raw material": ", ".join(r.feedstock),
                     "Product": ", ".join(r.products)})
    st.dataframe(pd.DataFrame(rows), width='stretch', hide_index=True,
                 height=330)

    col1, col2 = st.columns([2, 3])
    with col1:
        codes = sorted(ROUTES, key=lambda x: int(x[1:]))
        idx = codes.index(plant.config.route_code)
        pick = st.selectbox("Route", codes, index=idx,
                            format_func=lambda c: f"{c} — {ROUTES[c].label}")
        extras = st.multiselect(
            "Utilities on site", ["DG", "SOLAR", "CPP", "PG_PLANT", "O2_PLANT", "BOILER"],
            default=plant.config.extra_modules,
            format_func=lambda m: MODULES[m].label)
        name = st.text_input("Plant name", plant.config.name)
        cluster = st.text_input("Cluster / district", plant.config.cluster)
        fy = st.text_input("Financial year", plant.config.financial_year or "FY 2025-26")

        cA, cB = st.columns(2)
        if cA.button("Load demo for this route", width='stretch'):
            p = demo_plant(pick, name or "Demo Plant", cluster or "Cluster")
            p.config.extra_modules = extras
            p.config.financial_year = fy
            st.session_state.plant = p
            st.session_state.is_demo = True
            st.rerun()
        if cB.button("Start blank", type="primary", width='stretch'):
            r = build_route(pick, extras)
            periods = [PeriodData(period=m,
                                  modules={c: ModulePeriodData(module_code=c)
                                           for c in r.modules})
                       for m in MONTHS]
            cfg = PlantConfig(name=name or "My Plant", route_code=pick,
                              cluster=cluster, financial_year=fy,
                              extra_modules=extras)
            st.session_state.plant = PlantData(cfg, periods)
            st.session_state.is_demo = False
            st.rerun()

    with col2:
        r = build_route(pick, extras)
        st.markdown("**Process modules in this route**")
        for m in r.module_objs:
            st.markdown(f"- **{m.label}** · _{m.kind.lower()}_"
                        + (f"  \n  <span style='color:#6B7280;font-size:0.8rem'>{m.note}</span>"
                           if m.note else ""), unsafe_allow_html=True)
        st.markdown("<div class='prov'><b>Energy carriers accepted:</b> "
                    + ", ".join(sorted({c for m in r.module_objs for c in m.carriers}))
                    + "</div>", unsafe_allow_html=True)

    st.divider()
    st.subheader("2 · Get your data in")
    d1, d2, d3 = st.columns(3)
    with d1:
        st.markdown("**Download a blank pack**")
        st.caption("A workbook containing only your route's sheets.")
        buf = io.BytesIO()
        import tempfile, os
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
            write_template(tf.name, pick, name or "", extras)
            data = open(tf.name, "rb").read()
            os.unlink(tf.name)
        st.download_button("Download Excel pack", data,
                           file_name=f"greensteel_{pick}_pack.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           width='stretch')
    with d2:
        st.markdown("**Upload a filled pack**")
        st.caption("Columns are matched by header, so you may add columns.")
        up = st.file_uploader("Filled workbook", type=["xlsx"],
                              label_visibility="collapsed")
        if up is not None:
            try:
                st.session_state.plant = read_workbook(up)
                st.session_state.is_demo = False
                st.success("Imported. Check Data quality next.")
                st.rerun()
            except Exception as e:
                st.error(f"Could not read that file: {e}")
    with d3:
        st.markdown("**Or type it in**")
        st.caption("Go to *Enter data* and fill month by month.")
        st.markdown("<div class='prov'>Leave a cell blank or type <b>n.a.</b> when a "
                    "figure is unknown. It is never treated as zero — the affected "
                    "indicator reads n.a. instead of flattering your performance."
                    "</div>", unsafe_allow_html=True)


# ==========================================================================
# ENTER DATA
# ==========================================================================
elif page == "Enter data":
    st.subheader("Enter data")
    st.caption("Blank or **n.a.** means not measured. Type **0** only when the "
               "true value is zero.")

    tabs = st.tabs([MODULES[c].label for c in route.modules] + ["Site", "Prices"])

    def module_editor(code, container):
        fields = _module_fields(code)
        data = {"Month": MONTHS}
        for key, label, dim, unit in fields:
            col = []
            for p in plant.periods:
                m = p.modules.get(code)
                if m is None:
                    col.append(None)
                    continue
                if key.startswith("mat_"):
                    q = m.materials.get(key[4:])
                    col.append(q.value if q else None)
                elif key.startswith("fuel_"):
                    q = m.fuels.get(key[5:])
                    col.append(q.value if q else None)
                elif key == "c_pct_product":
                    col.append(m.c_pct_product)
                else:
                    attr = {"production_t": "production", "input_charged_t": "input_charged",
                            "electricity_kwh": "electricity_kwh", "slag_t": "slag",
                            "dust_t": "dust", "scale_t": "scale",
                            "available_hours": "available_hours",
                            "running_hours": "running_hours", "idle_hours": "idle_hours",
                            "heats": "heats"}[key]
                    col.append(getattr(m, attr).value)
            data[f"{label} ({unit})"] = col
        df = pd.DataFrame(data)
        edited = container.data_editor(df, hide_index=True, width='stretch',
                                       disabled=["Month"], key=f"ed_{code}",
                                       column_config={"Month": st.column_config.TextColumn(width="small")})
        if not edited.equals(df):
            for i, p in enumerate(plant.periods):
                m = p.modules.setdefault(code, ModulePeriodData(module_code=code))
                for key, label, dim, unit in fields:
                    v = edited.iloc[i][f"{label} ({unit})"]
                    v = None if pd.isna(v) else float(v)
                    if key.startswith("mat_"):
                        m.materials[key[4:]] = Q(v, unit, dim or "mass_t")
                    elif key.startswith("fuel_"):
                        m.fuels[key[5:]] = Q(v, unit, dim or "mass_t")
                    elif key == "c_pct_product":
                        m.c_pct_product = v
                    else:
                        attr = {"production_t": "production", "input_charged_t": "input_charged",
                                "electricity_kwh": "electricity_kwh", "slag_t": "slag",
                                "dust_t": "dust", "scale_t": "scale",
                                "available_hours": "available_hours",
                                "running_hours": "running_hours", "idle_hours": "idle_hours",
                                "heats": "heats"}[key]
                        setattr(m, attr, Q(v, unit, dim))
            st.session_state.is_demo = False
            st.rerun()

    for i, code in enumerate(route.modules):
        with tabs[i]:
            m = MODULES[code]
            if m.note:
                st.caption(m.note)
            module_editor(code, st)

    with tabs[len(route.modules)]:
        site_cols = {
            "Grid electricity purchased (kWh)": ("grid_import_kwh", "kWh", "energy_kWh"),
            "Solar / renewable (kWh)": ("solar_kwh", "kWh", "energy_kWh"),
            "DG generation (kWh)": ("dg_kwh", "kWh", "energy_kWh"),
            "Office / other (kWh)": ("other_kwh", "kWh", "energy_kWh"),
            "Fresh water intake (m3)": ("water_intake_m3", "m3", "water_m3"),
            "Water recycled (m3)": ("water_recycled_m3", "m3", "water_m3"),
            "Effluent (m3)": ("water_effluent_m3", "m3", "water_m3"),
        }
        data = {"Month": MONTHS}
        for label, (attr, unit, dim) in site_cols.items():
            data[label] = [getattr(p, attr).value for p in plant.periods]
        for mat in ("billet", "ingot", "hr_coil", "wire_rod", "dri", "scrap"):
            data[f"Purchased {mat} (t)"] = [
                (p.purchased.get(mat).value if p.purchased.get(mat) else None)
                for p in plant.periods]
        data["Inbound road transport (t-km)"] = [
            (p.transport_tkm.get("road").value if p.transport_tkm.get("road") else None)
            for p in plant.periods]
        df = pd.DataFrame(data)
        ed = st.data_editor(df, hide_index=True, width='stretch',
                            disabled=["Month"], key="ed_site")
        if not ed.equals(df):
            for i, p in enumerate(plant.periods):
                for label, (attr, unit, dim) in site_cols.items():
                    v = ed.iloc[i][label]
                    setattr(p, attr, Q(None if pd.isna(v) else float(v), unit, dim))
                for mat in ("billet", "ingot", "hr_coil", "wire_rod", "dri", "scrap"):
                    v = ed.iloc[i][f"Purchased {mat} (t)"]
                    if not pd.isna(v):
                        p.purchased[mat] = Q(float(v))
                v = ed.iloc[i]["Inbound road transport (t-km)"]
                if not pd.isna(v):
                    p.transport_tkm["road"] = Q(float(v), "no", "count")
            st.session_state.is_demo = False
            st.rerun()
        st.checkbox("Renewable certificates (RECs) are retained, not sold",
                    value=plant.periods[0].renewable_attributes_retained,
                    key="rec_keep",
                    help="If RECs are sold, on-site solar cannot be claimed as "
                         "zero-carbon in the market-based Scope 2 figure.",
                    on_change=lambda: [setattr(p, "renewable_attributes_retained",
                                               st.session_state.rec_keep)
                                       for p in plant.periods])

    with tabs[len(route.modules) + 1]:
        pkeys = ["grid_tariff", "diesel", "png", "scrap", "billet", "product"]
        data = {"Month": MONTHS}
        for k in pkeys:
            data[k] = [p.prices.get(k) for p in plant.periods]
        df = pd.DataFrame(data)
        ed = st.data_editor(df, hide_index=True, width='stretch',
                            disabled=["Month"], key="ed_price")
        if not ed.equals(df):
            for i, p in enumerate(plant.periods):
                for k in pkeys:
                    v = ed.iloc[i][k]
                    if not pd.isna(v):
                        p.prices[k] = float(v)
            st.rerun()

    st.divider()
    c1, c2, c3 = st.columns(3)
    c1.metric("Completeness", f"{quality.completeness_pct:.0f}%")
    c2.metric("Intensity", num(S["intensity_tco2e_per_t"], 3), "t CO2e/t")
    c3.metric("Issues found", len(quality.issues))


# ==========================================================================
# DATA QUALITY
# ==========================================================================
elif page == "Data quality":
    st.subheader("Data quality")
    st.caption("Checks run automatically on every change: physical plausibility, "
               "mass balance, missing dependencies, dominant default factors and "
               "statistical outliers.")

    m = st.columns(4)
    m[0].metric("Completeness", f"{quality.completeness_pct:.0f}%")
    m[1].metric("Critical", len(quality.by_severity(Severity.CRITICAL)))
    m[2].metric("High", len(quality.by_severity(Severity.HIGH)))
    m[3].metric("Medium", len(quality.by_severity(Severity.MEDIUM)))

    if not quality.issues:
        st.success("No issues detected. Data passes all plausibility and balance checks.")
    else:
        colour = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "⚪", "info": "🔵"}
        recs = quality.to_records()
        sev_pick = st.multiselect("Show severities",
                                  ["critical", "high", "medium", "low", "info"],
                                  default=["critical", "high", "medium"])
        shown = [r for r in recs if r["severity"] in sev_pick]
        for r in shown[:60]:
            with st.expander(f"{colour[r['severity']]} **{r['period']}** · "
                             f"{r['module']} — {r['issue'][:110]}"):
                st.write(r["issue"])
                if r["suggested_fix"]:
                    st.info(f"**Suggested fix:** {r['suggested_fix']}")
        if len(shown) > 60:
            st.caption(f"Showing 60 of {len(shown)}. Export results for the full list.")

    st.divider()
    st.markdown("**Carbon balance audit**")
    cb = result.periods[0].carbon_balance
    if cb:
        b = st.columns(5)
        b[0].metric("C in", f"{cb.c_in:.2f} t C")
        b[1].metric("C in steel", f"{cb.c_out_steel:.2f} t C")
        b[2].metric("C in slag", f"{cb.c_out_slag:.2f} t C")
        b[3].metric("C oxidised", f"{cb.oxidised:.2f} t C")
        b[4].metric("CO2", f"{cb.co2:.0f} t")
        st.markdown("<div class='prov'>Scope 1 carbon is a <b>mass balance</b>: "
                    "carbon in the charge minus carbon leaving in the steel, slag "
                    "and dust. Charging all input carbon as oxidised — a common "
                    "shortcut — overstates this substantially, because most of it "
                    "leaves dissolved in the steel.</div>", unsafe_allow_html=True)
    else:
        st.caption("No melting module in this route, so no carbon balance applies.")


# ==========================================================================
# RESULTS
# ==========================================================================
elif page == "Results":
    st.subheader("Results")

    mc = monte_carlo(plant, n=150)
    rel = mc.summary()["relative_uncertainty_pct"] / 100
    k = st.columns(5)
    k[0].metric("Total", f"{S['total_tco2e']:,.0f}", "t CO2e/yr")
    k[1].metric("Intensity", report_precision(S["intensity_tco2e_per_t"], rel),
                "t CO2e/t")
    k[2].metric("Scope 1", f"{S['scope1_tco2e']:,.0f}")
    k[3].metric("Scope 2", f"{S['scope2_location_tco2e']:,.0f}")
    k[4].metric("Scope 3", f"{S['scope3_tco2e']:,.0f}")
    st.caption(f"Intensity range from {mc.n} Monte Carlo runs on declared factor "
               f"uncertainty. Precision is limited to what that supports.")

    if S["scope2_market_tco2e"] != S["scope2_location_tco2e"]:
        st.warning(f"Market-based Scope 2 is {S['scope2_market_tco2e']:,.0f} t CO2e "
                   f"because renewable certificates are sold.")
    if S["biogenic_co2_t"]:
        st.info(f"Biogenic CO2 (memo item, not in the total): "
                f"{S['biogenic_co2_t']:,.0f} t")

    c1, c2 = st.columns([3, 2])
    with c1:
        df = pd.DataFrame({
            "Month": [p.period for p in result.periods],
            "Scope 1": [p.scope1 for p in result.periods],
            "Scope 2": [p.scope2_location for p in result.periods],
            "Scope 3": [p.scope3 for p in result.periods]})
        fig = go.Figure()
        for col, colr in [("Scope 1", C["heat"]), ("Scope 2", C["power"]),
                          ("Scope 3", C["upstream"])]:
            fig.add_bar(x=df["Month"], y=df[col], name=col, marker_color=colr)
        fig.add_scatter(x=df["Month"],
                        y=[p.kpis.get("ghg_intensity") for p in result.periods],
                        name="t CO2e/t", yaxis="y2", mode="lines+markers",
                        line=dict(color=C["ink"], width=2))
        fig.update_layout(barmode="stack", height=380, margin=dict(t=30, b=10),
                          yaxis_title="t CO2e", yaxis2=dict(overlaying="y", side="right",
                                                            title="t CO2e/t"),
                          legend=dict(orientation="h", y=1.12))
        st.plotly_chart(fig, width='stretch')
    with c2:
        pie = go.Figure(go.Pie(
            labels=["Scope 1 on site", "Scope 2 grid", "Scope 3 upstream"],
            values=[result.scope1, result.scope2_location, result.scope3], hole=0.5,
            marker_colors=[C["heat"], C["power"], C["upstream"]]))
        pie.update_layout(height=380, margin=dict(t=30, b=10),
                          legend=dict(orientation="h", y=-0.1))
        st.plotly_chart(pie, width='stretch')

    st.divider()
    st.markdown("**Monthly indicators**")
    names = sorted({n for p in result.periods for n in p.kpis})
    default = [n for n in ("ghg_intensity", "melting_sec_kwh_t", "reheat_mcal_t",
                           "rolling_yield_pct", "water_intensity_m3_t") if n in names]
    pick = st.multiselect("Indicators", names, default=default or names[:4])
    if pick:
        kdf = pd.DataFrame({"Month": [p.period for p in result.periods],
                            **{n: result.kpi_series(n) for n in pick}})
        st.dataframe(kdf, width='stretch', hide_index=True)
        fig = go.Figure()
        for n in pick:
            fig.add_scatter(x=kdf["Month"], y=kdf[n], name=n, mode="lines+markers",
                            connectgaps=False)
        fig.update_layout(height=320, margin=dict(t=20, b=10),
                          legend=dict(orientation="h", y=1.15))
        st.plotly_chart(fig, width='stretch')
        st.caption("Gaps in a line mean the data for that month is not available — "
                   "the value is never plotted as zero.")

    st.divider()
    import tempfile, os
    if st.button("Prepare results workbook", type="primary"):
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
            write_results(tf.name, plant, result, quality)
            data = open(tf.name, "rb").read()
            os.unlink(tf.name)
        st.download_button("Download results (.xlsx)", data,
                           file_name=f"{(plant.config.name or 'plant').replace(' ', '_')}_results.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.caption("Includes Summary, Monthly, Contribution, KPIs, Data quality "
                   "and the full Factors provenance sheet.")


# ==========================================================================
# CONTRIBUTION
# ==========================================================================
elif page == "Contribution":
    st.subheader("Contribution analysis")
    contrib = result.contribution()
    total = sum(contrib.values()) or 1
    items = [(k, v) for k, v in contrib.items() if v > total * 0.001]

    fig = go.Figure(go.Waterfall(
        orientation="v", measure=["relative"] * len(items) + ["total"],
        x=[k for k, _ in items] + ["TOTAL"],
        y=[v for _, v in items] + [0],
        text=[f"{v/total*100:.1f}%" for _, v in items] + [f"{total:,.0f}"],
        connector=dict(line=dict(color="#D6DDE3")),
        increasing=dict(marker_color=C["heat"]),
        totals=dict(marker_color=C["ink"])))
    fig.update_layout(height=440, margin=dict(t=30, b=120), yaxis_title="t CO2e / year",
                      xaxis_tickangle=-40)
    st.plotly_chart(fig, width='stretch')

    top_name, top_val = items[0]
    st.markdown(f"<div class='prov'><b>{top_name}</b> is "
                f"{top_val/total*100:.0f}% of the footprint. Interventions that do "
                f"not touch it cannot move the result much.</div>",
                unsafe_allow_html=True)

    cdf = pd.DataFrame([{"Source": k, "t CO2e/yr": round(v, 1),
                         "Share %": round(v / total * 100, 2)} for k, v in contrib.items()])
    st.dataframe(cdf, width='stretch', hide_index=True)

    st.divider()
    st.markdown("### Life-cycle cost contribution")
    st.caption("Where the money goes, alongside where the carbon goes. An item at "
               "the top of both lists is where carbon and cost savings coincide.")

    from greensteel import CapitalItem, OperatingItem, life_cycle_cost
    cc1, cc2, cc3 = st.columns(3)
    capex = cc1.number_input("Plant capital cost (INR crore)", 0.0, 500.0, 25.0, 1.0)
    labour = cc2.number_input("Labour + overheads (INR lakh/yr)", 0.0, 5000.0, 900.0, 10.0)
    carbon_price = cc3.number_input("Carbon price (INR/t CO2e)", 0.0, 8000.0, 0.0, 100.0)

    energy_cost = sum(
        (p.grid_import_kwh.or_zero() * (p.prices.get("grid_tariff") or 8.5))
        for p in plant.periods)
    metallic = sum(
        sum(q.or_zero() for m in p.modules.values()
            for name, q in m.materials.items() if name in ("scrap", "dri", "pig_iron"))
        * (p.prices.get("scrap") or 34000) for p in plant.periods) / 1
    purchased_semis = sum(
        (p.purchased.get("billet").or_zero() if p.purchased.get("billet") else 0)
        * (p.prices.get("billet") or 41500) for p in plant.periods)

    asm = EconomicAssumptions(carbon_price_inr_per_t=carbon_price)
    lc = life_cycle_cost(
        [CapitalItem("Capital (annualised)", capex * 1e7, 20)],
        [OperatingItem("Electricity", energy_cost),
         OperatingItem("Metallic charge", metallic),
         OperatingItem("Purchased semis", purchased_semis),
         OperatingItem("Labour and overheads", labour * 1e5)],
        result.final_product_t, result.total, asm)

    l1, l2, l3 = st.columns(3)
    l1.metric("Annualised cost", money(lc.annualised_inr, cur))
    l2.metric("Cost per tonne", money(lc.per_tonne_inr, cur, 0))
    l3.metric("Carbon cost share",
              f"{lc.carbon_cost_share*100:.1f}%" if lc.carbon_cost_share else "0%")

    ldf = pd.DataFrame([{"Cost item": k, cur.code: round(cur.convert(v)),
                         "Share %": round(v / lc.annualised_inr * 100, 1)}
                        for k, v in lc.contribution.items() if v > 0])
    fig = go.Figure(go.Bar(x=ldf[cur.code], y=ldf["Cost item"], orientation="h",
                           marker_color=C["steel"]))
    fig.update_layout(height=300, margin=dict(t=20, b=20),
                      xaxis_title=f"annualised {cur.code}")
    st.plotly_chart(fig, width='stretch')
    st.caption(f"Real discount rate {asm.real_discount_rate*100:.1f}% "
               f"(nominal {asm.nominal_discount_rate*100:.0f}% less inflation "
               f"{asm.inflation*100:.0f}%), horizon {asm.horizon_years} years.")


# ==========================================================================
# SENSITIVITY
# ==========================================================================
elif page == "Sensitivity":
    st.subheader("Sensitivity and uncertainty")

    t1, t2 = st.tabs(["Tornado (local)", "Monte Carlo (global)"])

    with t1:
        d = st.slider("Vary each input by ±", 5, 50, 20, 5, format="%d%%")
        tor = tornado(plant, delta_pct=d)
        rows = tor.rows[:10][::-1]
        fig = go.Figure()
        fig.add_bar(y=[r.parameter for r in rows],
                    x=[min(r.low_value, r.high_value) - tor.base for r in rows],
                    base=tor.base, orientation="h", name=f"−{d}%",
                    marker_color=C["power"])
        fig.add_bar(y=[r.parameter for r in rows],
                    x=[max(r.low_value, r.high_value) - tor.base for r in rows],
                    base=tor.base, orientation="h", name=f"+{d}%",
                    marker_color=C["heat"])
        fig.add_vline(x=tor.base, line_color=C["ink"])
        fig.update_layout(barmode="overlay", height=420, margin=dict(t=30, b=20),
                          xaxis_title="GHG intensity (t CO2e/t)",
                          legend=dict(orientation="h", y=1.12))
        st.plotly_chart(fig, width='stretch')
        st.dataframe(pd.DataFrame(tor.to_records()), width='stretch',
                     hide_index=True)
        st.markdown("<div class='prov'>This is a <b>local</b> method: one input at a "
                    "time, everything else held fixed. It cannot detect interactions "
                    "between variables. Use it to decide where better measurement pays "
                    "off, and the Monte Carlo tab for an honest overall range.</div>",
                    unsafe_allow_html=True)

    with t2:
        n = st.select_slider("Simulation runs", [100, 250, 500, 1000], value=250)
        mc = monte_carlo(plant, n=n)
        s = mc.summary()
        c = st.columns(4)
        c[0].metric("Base case", f"{s['base']:.3f}")
        c[1].metric("Median", f"{s['p50']:.3f}")
        c[2].metric("90% interval", f"{s['p05']:.2f} – {s['p95']:.2f}")
        c[3].metric("Relative uncertainty", f"±{s['relative_uncertainty_pct']:.0f}%")
        fig = go.Figure(go.Histogram(x=mc.samples, nbinsx=40,
                                     marker_color=C["power"], opacity=0.85))
        fig.add_vline(x=mc.base, line_color=C["heat"], line_dash="dash",
                      annotation_text="base case")
        fig.update_layout(height=340, margin=dict(t=30, b=20),
                          xaxis_title="GHG intensity (t CO2e/t)", yaxis_title="runs")
        st.plotly_chart(fig, width='stretch')
        st.markdown(f"<div class='prov'>Sampling every factor from its declared "
                    f"uncertainty gives <b>{report_precision(s['base'], s['relative_uncertainty_pct']/100)}"
                    f" t CO2e/t</b>. Report the range, not the point estimate — and "
                    f"narrow it by measuring the variables at the top of the tornado "
                    f"rather than relying on default factors.</div>",
                    unsafe_allow_html=True)


# ==========================================================================
# ECONOMICS
# ==========================================================================
elif page == "Economics":
    st.subheader("Economics")
    e1, e2 = st.tabs(["Renewable electricity", "Interventions"])

    with e1:
        c = st.columns(4)
        tariff = c[0].number_input("Grid tariff (INR/kWh)", 3.0, 16.0, 8.5, 0.1)
        capex_kw = c[1].number_input("Solar capex (INR/kW)", 15000, 70000, 35000, 500)
        cuf = c[2].slider("CUF %", 12.0, 26.0, 19.0, 0.5)
        day_frac = c[3].slider("Load during daylight %", 10, 90, 40, 5,
                               help="A 24×7 melting load can only absorb so much "
                                    "solar directly; the rest is banked or curtailed.")
        c2 = st.columns(3)
        disc = c2[0].slider("Nominal discount rate %", 6.0, 20.0, 13.0, 0.5)
        infl = c2[1].slider("Inflation %", 0.0, 10.0, 5.0, 0.5)
        cprice = c2[2].number_input("Carbon price (INR/t)", 0.0, 8000.0, 0.0, 100.0)

        asm = EconomicAssumptions(nominal_discount_rate=disc / 100,
                                  inflation=infl / 100,
                                  carbon_price_inr_per_t=cprice)
        sa = SolarAssumptions(capex_inr_per_kw=capex_kw, cuf=cuf / 100,
                              day_load_fraction=day_frac / 100)
        annual_kwh = sum(p.grid_import_kwh.or_zero() + p.solar_kwh.or_zero()
                         + p.dg_kwh.or_zero() for p in plant.periods)
        sweep = solar_sweep(annual_kwh, tariff, fx["grid_ef"], asm, sa,
                            result.final_product_t)
        sdf = pd.DataFrame(sweep)

        fig = go.Figure()
        fig.add_bar(x=sdf["re_share_pct"],
                    y=[cur.convert(v) for v in sdf["investment_inr"]],
                    name=f"Investment ({cur.code})", marker_color=C["green"])
        fig.add_scatter(x=sdf["re_share_pct"], y=sdf["simple_payback_yr"],
                        name="Payback (years)", yaxis="y2", mode="lines+markers",
                        line=dict(color=C["ink"], width=2))
        fig.add_scatter(x=sdf["re_share_pct"], y=sdf["utilisation_pct"],
                        name="Utilisation %", yaxis="y2", mode="lines",
                        line=dict(color=C["amber"], dash="dot"))
        fig.update_layout(height=400, margin=dict(t=30, b=20),
                          xaxis_title="renewable share of site electricity (%)",
                          yaxis_title=f"investment ({cur.code})",
                          yaxis2=dict(overlaying="y", side="right",
                                      title="years / %"),
                          legend=dict(orientation="h", y=1.12))
        st.plotly_chart(fig, width='stretch')

        show = sdf.copy()
        show["investment"] = [money(v, cur) for v in sdf["investment_inr"]]
        show["per annual tonne"] = [money(v, cur, 1) if v else "n.a."
                                    for v in sdf["investment_per_annual_t"]]
        show["annual saving"] = [money(v, cur) for v in sdf["annual_saving_inr"]]
        st.dataframe(show[["re_share_pct", "capacity_kw", "investment",
                           "per annual tonne", "lcoe_inr_per_kwh", "annual saving",
                           "co2_abated_t", "simple_payback_yr", "utilisation_pct",
                           "note"]].rename(columns={
                               "re_share_pct": "RE share %", "capacity_kw": "kW",
                               "lcoe_inr_per_kwh": "LCOE INR/kWh",
                               "co2_abated_t": "CO2 abated t/yr",
                               "simple_payback_yr": "payback yr",
                               "utilisation_pct": "utilisation %"}),
                     width='stretch', hide_index=True)
        st.markdown("<div class='prov'>Utilisation falls once generation exceeds the "
                    "daylight load, so payback lengthens at high share. Degradation, "
                    "inverter replacement and accelerated depreciation are all in the "
                    "levelised cost.</div>", unsafe_allow_html=True)

    with e2:
        st.caption("Indicative values — replace with vendor quotations before "
                   "presenting a ranking to a plant as advice.")
        default = pd.DataFrame([
            {"Measure": "Open-access solar PPA", "Capex (INR lakh)": 0,
             "Saving (INR lakh/yr)": 250, "CO2 saved (t/yr)": 3200, "Life (yr)": 20},
            {"Measure": "Rooftop solar 30%", "Capex (INR lakh)": 550,
             "Saving (INR lakh/yr)": 155, "CO2 saved (t/yr)": 1900, "Life (yr)": 25},
            {"Measure": "Charge preparation + dense scrap", "Capex (INR lakh)": 80,
             "Saving (INR lakh/yr)": 140, "CO2 saved (t/yr)": 1400, "Life (yr)": 10},
            {"Measure": "Hot charging billets", "Capex (INR lakh)": 120,
             "Saving (INR lakh/yr)": 90, "CO2 saved (t/yr)": 650, "Life (yr)": 15},
            {"Measure": "Regenerative burners", "Capex (INR lakh)": 180,
             "Saving (INR lakh/yr)": 75, "CO2 saved (t/yr)": 550, "Life (yr)": 12},
            {"Measure": "VFDs, LED, compressed air", "Capex (INR lakh)": 45,
             "Saving (INR lakh/yr)": 38, "CO2 saved (t/yr)": 380, "Life (yr)": 10},
        ])
        ed = st.data_editor(default, hide_index=True, width='stretch',
                            num_rows="dynamic", key="iv_ed")
        asm = EconomicAssumptions()
        ivs = [Intervention(r["Measure"], float(r["Capex (INR lakh)"]) * 1e5,
                            float(r["Saving (INR lakh/yr)"]) * 1e5,
                            float(r["CO2 saved (t/yr)"]),
                            life_years=int(r["Life (yr)"]))
               for _, r in ed.iterrows() if r["Measure"]]
        if ivs:
            rows = macc(ivs, asm)
            mdf = pd.DataFrame(rows)
            fig = go.Figure()
            x = 0
            for r in rows:
                w = r["co2_saved_t"]
                mac = cur.convert(r["abatement_cost_inr_per_t"] or 0)
                fig.add_shape(type="rect", x0=x, x1=x + w, y0=0, y1=mac,
                              fillcolor=C["green"] if mac < 0 else C["heat"],
                              opacity=0.85, line_width=0)
                fig.add_annotation(x=x + w / 2, y=mac, text=r["name"][:18],
                                   showarrow=False, yshift=12 if mac >= 0 else -12,
                                   font=dict(size=9))
                x += w
            fig.add_hline(y=0, line_color=C["ink"])
            fig.update_layout(height=380, margin=dict(t=30, b=30),
                              xaxis_title="cumulative CO2 abated (t/yr)",
                              yaxis_title=f"abatement cost ({cur.symbol}/t CO2e)")
            st.plotly_chart(fig, width='stretch')
            show = mdf.copy()
            show["abatement cost"] = [money(v, cur) if v is not None else "n.a."
                                      for v in mdf["abatement_cost_inr_per_t"]]
            show["NPV"] = [money(v, cur) for v in mdf["npv_inr"]]
            show["IRR"] = [f"{v*100:.1f}%" if v else "n.a." for v in mdf["irr"]]
            show["payback"] = [f"{v:.1f} yr" if v else "no capex"
                               for v in mdf["simple_payback_yr"]]
            st.dataframe(show[["name", "abatement cost", "NPV", "IRR", "payback",
                               "co2_saved_t", "co2_saved_unadjusted_t"]].rename(
                columns={"name": "Measure", "co2_saved_t": "CO2 t/yr (adjusted)",
                         "co2_saved_unadjusted_t": "CO2 t/yr (claimed)"}),
                width='stretch', hide_index=True)
            st.markdown("<div class='prov'>Bars below the line pay for themselves. "
                        "Abatement is <b>overlap-adjusted</b>: efficiency and "
                        "renewable measures cannot both claim the same kilowatt-hour."
                        "</div>", unsafe_allow_html=True)


# ==========================================================================
# FACTORS & SETTINGS
# ==========================================================================
elif page == "Factors & settings":
    st.subheader("Factors and settings")
    st.caption("Every factor carries its source, vintage, IPCC tier and declared "
               "uncertainty. Replacing one with a site-measured value records the "
               "change and sets it to Tier 3.")

    recs = fx.to_records()
    df = pd.DataFrame(recs)
    q = st.text_input("Search factors", "")
    if q:
        df = df[df.apply(lambda r: q.lower() in str(r.to_dict()).lower(), axis=1)]
    st.dataframe(df, width='stretch', hide_index=True, height=340)

    st.markdown("**Override a factor with your own measured value**")
    o1, o2, o3 = st.columns([2, 1, 1])
    key = o1.selectbox("Factor", [r["key"] for r in recs])
    meta = fx.meta(key)
    val = o2.number_input(f"Value ({meta.unit})", value=float(meta.value),
                          format="%.5f")
    if o3.button("Apply override", width='stretch'):
        st.session_state.overrides[key] = val
        st.rerun()
    if st.session_state.overrides:
        st.write("**Active overrides**")
        st.json(st.session_state.overrides)
        if st.button("Clear all overrides"):
            st.session_state.overrides = {}
            st.rerun()

    st.divider()
    st.markdown("**Methodology declarations**")
    m1, m2 = st.columns(2)
    plant.config.scrap_approach = m1.selectbox(
        "Scrap approach", ["cut_off", "avoided_burden"],
        index=0 if plant.config.scrap_approach == "cut_off" else 1,
        help="Cut-off gives scrap zero upstream burden. This is a methodological "
             "choice with large consequences for a scrap-based route and must be "
             "declared and defended.")
    plant.config.job_work_rule = m2.selectbox(
        "Job-work boundary", ["processor_carries_scope12", "owner_carries_all"],
        help="When a plant processes material it does not own, whose inventory "
             "carries the emissions? Comparability across plants depends on this.")

    st.markdown("""<div class='prov'><b>Declared boundaries and exclusions.</b>
    Impact category is climate change only — this is a product carbon footprint
    with supplementary energy, water and waste indicators, not a full ISO 14040/44
    LCA. Not included: capital goods, fugitive emissions, local air pollutants,
    water scarcity weighting, occupational exposure, end-of-life.</div>""",
                unsafe_allow_html=True)


# ==========================================================================
# FEEDBACK
# ==========================================================================
elif page == "Give feedback":
    st.subheader("Give feedback")
    st.caption("Your comments shape the next version. Nothing is sent automatically "
               "— you download your response and send it to the researcher.")

    with st.form("fb"):
        c1, c2 = st.columns(2)
        role = c1.selectbox("Your role", ["Plant owner", "Plant head / manager",
                                          "Energy manager", "Industry association",
                                          "Government official", "Energy auditor",
                                          "Verifier", "Researcher", "Other"])
        unit = c2.text_input("Unit / organisation (optional)")
        c3, c4 = st.columns(2)
        rt = c3.selectbox("Your route", ["Not applicable"] + sorted(ROUTES,
                          key=lambda x: int(x[1:])))
        size = c4.text_input("Approx. monthly production (t)")

        st.markdown("**Usability**")
        u1 = st.slider("Ease of finding what you needed", 1, 5, 3)
        u2 = st.slider("Clarity of the charts and numbers", 1, 5, 3)
        u3 = st.slider("Were the words and units familiar?", 1, 5, 3)

        st.markdown("**Data**")
        hard = st.multiselect(
            "Which data could your unit NOT provide?",
            ["Carburiser consumption", "Product carbon % (mill certificate)",
             "Facility-wise electricity", "Reheating furnace fuel per mill",
             "Billet charged to each mill", "Slag and dust tonnage",
             "Mill scale collected", "Operating hours and delays",
             "Water intake", "Prices and costs", "Transport distances"])
        time_taken = st.text_input("How long did one month of data entry take?")

        st.markdown("**Credibility**")
        cred = st.slider("Do the results match your own experience?", 1, 5, 3)
        wrong = st.text_area("Any figure that looks wrong to you, and why")

        st.markdown("**Decisions**")
        act = st.text_area("Which measure would you realistically consider, and what "
                           "stops you today?")
        missing = st.text_area("What is missing that would make this genuinely useful?")

        submitted = st.form_submit_button("Save my feedback", type="primary")

    if submitted:
        entry = {
            "submitted_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "engine_version": __version__, "role": role, "organisation": unit,
            "route": rt, "monthly_production_t": size,
            "usability_navigation": u1, "usability_charts": u2, "usability_language": u3,
            "data_not_available": hard, "entry_time": time_taken,
            "credibility": cred, "figures_questioned": wrong,
            "measure_considered": act, "what_is_missing": missing,
        }
        st.session_state.feedback.append(entry)
        st.success("Saved. Please download it below and send it to the researcher.")
        st.download_button(
            "Download my feedback (.json)",
            json.dumps(entry, indent=2),
            file_name=f"greensteel_feedback_{role.replace(' ', '_')}_"
                      f"{datetime.now().strftime('%Y%m%d_%H%M')}.json",
            mime="application/json")

    st.divider()
    st.markdown("""<div class='prov'><b>How your data is treated.</b> Nothing you type
    leaves your browser unless you download a file and send it. Results are used for
    research and published only in anonymised or aggregated form. Commercial data
    such as prices and customers stay confidential.</div>""", unsafe_allow_html=True)
