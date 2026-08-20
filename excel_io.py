"""
Excel bridge.

Import matches columns by HEADER TEXT, not position. The prototype matched
by column index, so inserting a column in the workbook silently shifted every
reading into the wrong field - a high-probability failure once plants edit
the pack. Header matching is tolerant of column moves, extra columns and
minor wording changes.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .routes import MODULES, ROUTES, Route, build_route
from .schema import (ModulePeriodData, PeriodData, PlantConfig, PlantData, Q,
                     Provenance, parse_value)

MONTHS = ["Apr", "May", "Jun", "Jul", "Aug", "Sep",
          "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]

_INK = "1B2733"
_HDR = PatternFill("solid", fgColor=_INK)
_IN = PatternFill("solid", fgColor="FFF7E0")
_CALC = PatternFill("solid", fgColor="E2EFDA")
_NA = PatternFill("solid", fgColor="F5F5F5")
_THIN = Side(style="thin", color="B0B0B0")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _norm(s) -> str:
    """Normalise a header for tolerant matching."""
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").strip().lower()).strip("_")


# Field key -> (dimension, default unit, human label)
_FIELD_SPEC = {
    "production_t": ("mass_t", "t", "Production"),
    "input_charged_t": ("mass_t", "t", "Input charged"),
    "electricity_kwh": ("energy_kWh", "kWh", "Electricity consumed"),
    "slag_t": ("mass_t", "t", "Slag generated"),
    "dust_t": ("mass_t", "t", "Dust collected"),
    "scale_t": ("mass_t", "t", "Mill scale collected"),
    "c_pct_product": (None, "%C", "Product carbon (mill test certificate)"),
    "available_hours": ("hours", "h", "Available hours"),
    "running_hours": ("hours", "h", "Running hours"),
    "idle_hours": ("hours", "h", "Idle hours"),
    "heats": ("count", "no", "Heats completed"),
}

_MATERIAL_UNITS = {"oxygen": ("count", "kNm3"), "nitrogen_argon": ("count", "kNm3")}
_FUEL_UNITS = {
    "coal": ("mass_t", "t"), "coke": ("mass_t", "t"), "petcoke": ("mass_t", "t"),
    "biomass": ("mass_t", "t"), "biochar": ("mass_t", "t"),
    "fo": ("volume_L", "L"), "lshs": ("volume_L", "L"), "diesel": ("volume_L", "L"),
    "png": ("gas", "kg"), "lng": ("gas", "kg"), "lpg": ("gas", "kg"),
    "producer_gas": ("gas", "Nm3"), "electricity": ("energy_kWh", "kWh"),
}


def _module_fields(code: str) -> List[tuple]:
    """(field_key, label, dimension, unit) for one module."""
    m = MODULES[code]
    out: List[tuple] = []
    base = ["production_t", "input_charged_t", "electricity_kwh"]
    if m.kind == "MELTING":
        base += ["slag_t", "dust_t", "c_pct_product", "heats"]
    if m.kind == "ROLLING":
        base += ["scale_t"]
    if m.kind in ("MELTING", "ROLLING", "REHEATING"):
        base += ["available_hours", "running_hours", "idle_hours"]
    for k in base:
        dim, unit, label = _FIELD_SPEC[k]
        out.append((k, label, dim, unit))
    for mat in m.materials:
        dim, unit = _MATERIAL_UNITS.get(mat, ("mass_t", "t"))
        out.append((f"mat_{mat}", f"Material: {mat.replace('_', ' ')}", dim, unit))
    for fuel in m.carriers:
        if fuel == "electricity":
            continue
        dim, unit = _FUEL_UNITS.get(fuel, ("mass_t", "t"))
        out.append((f"fuel_{fuel}", f"Fuel: {fuel.replace('_', ' ')}", dim, unit))
    return out


_SITE_FIELDS = [
    ("grid_import_kwh", "Grid electricity purchased", "energy_kWh", "kWh"),
    ("grid_export_kwh", "Electricity exported to grid", "energy_kWh", "kWh"),
    ("solar_kwh", "Solar / renewable generated", "energy_kWh", "kWh"),
    ("dg_kwh", "DG set generation", "energy_kWh", "kWh"),
    ("other_kwh", "Office, lighting, other", "energy_kWh", "kWh"),
    ("water_intake_m3", "Fresh water intake", "water_m3", "m3"),
    ("water_recycled_m3", "Water recycled / reused", "water_m3", "m3"),
    ("water_effluent_m3", "Effluent discharged", "water_m3", "m3"),
]

_PURCHASED = ["billet", "bloom", "ingot", "slab", "hr_coil", "wire_rod",
              "dri", "pig_iron", "scrap", "ferro_alloy", "zinc"]


def write_template(path: str | Path, route_code: str, plant_name: str = "",
                   extra_modules: List[str] | None = None) -> Path:
    """Create a route-specific monthly data-entry workbook."""
    route = build_route(route_code, extra_modules or [])
    wb = Workbook()
    wb.remove(wb.active)

    # -- instructions --------------------------------------------------
    ws = wb.create_sheet("Instructions")
    lines = [
        (f"GreenSteel monthly data pack - {route.code}: {route.label}", True, 13),
        ("", False, 11),
        ("Fill the YELLOW cells for each month. Leave a cell BLANK or type n.a. "
         "when the figure is not known.", False, 11),
        ("A blank is treated as 'not available' and the affected indicator reads n.a. "
         "Type 0 only when the true value is zero.", False, 11),
        ("", False, 11),
        ("Columns are matched by their header text on import, so you may move or "
         "add columns; do not rename the headers.", False, 11),
        ("", False, 11),
        ("Sheets in this pack:", True, 11),
    ]
    for m in route.module_objs:
        lines.append((f"   {m.code} - {m.label} ({m.kind.lower()})", False, 11))
    lines += [
        ("   Site - electricity, water and purchased materials", False, 11),
        ("   Prices - tariffs and material prices for the economics", False, 11),
        ("", False, 11),
        ("Evidence to keep: electricity bills and meter log, fuel invoices and "
         "stock register, lab NCV certificates,", False, 10),
        ("mill test certificates (product carbon %), weighbridge slips, water "
         "bills or borewell meter log.", False, 10),
    ]
    for i, (t, b, sz) in enumerate(lines, start=1):
        c = ws.cell(row=i, column=1, value=t)
        c.font = Font(name="Arial", size=sz, bold=b)
    ws.column_dimensions["A"].width = 118

    def _grid(sheet, fields, title):
        sheet.cell(row=1, column=1, value=title).font = Font(name="Arial", size=12, bold=True)
        sheet.cell(row=2, column=1, value="Month").fill = _HDR
        sheet.cell(row=2, column=1).font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
        for j, (key, label, dim, unit) in enumerate(fields, start=2):
            c = sheet.cell(row=2, column=j, value=f"{label} ({unit})")
            c.fill = _HDR
            c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
            c.alignment = Alignment(wrap_text=True, horizontal="center", vertical="center")
            sheet.column_dimensions[get_column_letter(j)].width = 16
        sheet.column_dimensions["A"].width = 10
        for i, mon in enumerate(MONTHS, start=3):
            sheet.cell(row=i, column=1, value=mon).font = Font(name="Arial", size=10, bold=True)
            for j in range(2, len(fields) + 2):
                cell = sheet.cell(row=i, column=j)
                cell.fill = _IN
                cell.border = _BORDER
        sheet.freeze_panes = "B3"

    for m in route.module_objs:
        ws = wb.create_sheet(m.code[:31])
        _grid(ws, _module_fields(m.code), f"{m.label} ({m.kind.lower()})")

    ws = wb.create_sheet("Site")
    site = list(_SITE_FIELDS) + [
        (f"purchased_{p}", f"Purchased: {p.replace('_', ' ')}", "mass_t", "t")
        for p in _PURCHASED]
    site.append(("transport_road_tkm", "Inbound road transport", "count", "t-km"))
    _grid(ws, site, "Site-level electricity, water, purchased materials and transport")

    ws = wb.create_sheet("Prices")
    prices = [("price_grid_tariff", "Grid tariff", None, "INR/kWh"),
              ("price_diesel", "Diesel", None, "INR/L"),
              ("price_png", "PNG", None, "INR/kg"),
              ("price_coal", "Coal", None, "INR/t"),
              ("price_fo", "Furnace oil", None, "INR/L"),
              ("price_scrap", "Scrap", None, "INR/t"),
              ("price_billet", "Billet purchase", None, "INR/t"),
              ("price_product", "Finished product sale", None, "INR/t"),
              ("cost_labour", "Labour cost", None, "INR"),
              ("cost_maintenance", "Maintenance and consumables", None, "INR"),
              ("cost_other", "Other overheads", None, "INR")]
    _grid(ws, prices, "Prices and costs")

    ws = wb.create_sheet("Plant")
    meta = [("Plant name", plant_name), ("Route code", route.code),
            ("Route", route.label), ("Cluster", ""), ("State", ""),
            ("Financial year", ""), ("Contact", ""),
            ("Scrap approach", "cut_off"), ("GWP set", "AR6")]
    ws.cell(row=1, column=1, value="Plant details").font = Font(name="Arial", size=12, bold=True)
    for i, (k, v) in enumerate(meta, start=3):
        ws.cell(row=i, column=1, value=k).font = Font(name="Arial", size=10, bold=True)
        c = ws.cell(row=i, column=2, value=v)
        c.fill = _IN
        c.border = _BORDER
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 46

    path = Path(path)
    wb.save(path)
    return path


def read_workbook(path: str | Path, route_code: Optional[str] = None) -> PlantData:
    """Read a filled pack. Columns are located by header text."""
    wb = load_workbook(path, data_only=True)

    # plant metadata
    name, cluster, state, fy = "", "", "", ""
    code = route_code
    if "Plant" in wb.sheetnames:
        ws = wb["Plant"]
        meta = {}
        for row in ws.iter_rows(min_row=1, max_col=2, values_only=True):
            if row[0]:
                meta[_norm(row[0])] = row[1]
        name = meta.get("plant_name") or ""
        cluster = meta.get("cluster") or ""
        state = meta.get("state") or ""
        fy = meta.get("financial_year") or ""
        code = code or meta.get("route_code")
    if not code:
        raise ValueError(
            "Route code not found in the workbook. Enter it on the 'Plant' "
            "sheet next to 'Route code', or pass route_code explicitly.")
    code = str(code).strip()
    if code not in ROUTES:
        raise ValueError(
            f"The 'Plant' sheet gives route code '{code}', which is not a known "
            f"route. Valid codes: {', '.join(sorted(ROUTES, key=lambda c: int(c[1:])))}. "
            f"Check that the Route code cell has not been overwritten.")
    route = build_route(code)

    def header_map(ws) -> Dict[str, int]:
        out = {}
        for j, cell in enumerate(ws[2], start=1):
            if cell.value:
                out[_norm(cell.value)] = j
        return out

    def find(hmap: Dict[str, int], label: str, unit: str) -> Optional[int]:
        target = _norm(f"{label} ({unit})")
        if target in hmap:
            return hmap[target]
        lab = _norm(label)
        for k, j in hmap.items():          # tolerate unit changes
            if k.startswith(lab):
                return j
        return None

    periods: List[PeriodData] = []
    for i, mon in enumerate(MONTHS):
        pd_ = PeriodData(period=mon)
        row_idx = 3 + i

        for m in route.module_objs:
            if m.code not in wb.sheetnames:
                continue
            ws = wb[m.code]
            hmap = header_map(ws)
            mod = ModulePeriodData(module_code=m.code)
            for key, label, dim, unit in _module_fields(m.code):
                j = find(hmap, label, unit)
                if j is None:
                    continue
                raw = ws.cell(row=row_idx, column=j).value
                val = parse_value(raw)
                if key.startswith("mat_"):
                    mod.materials[key[4:]] = Q(val, unit, dim or "mass_t")
                elif key.startswith("fuel_"):
                    mod.fuels[key[5:]] = Q(val, unit, dim or "mass_t")
                elif key == "c_pct_product":
                    mod.c_pct_product = val
                elif key == "production_t":
                    mod.production = Q(val, unit, dim)
                elif key == "input_charged_t":
                    mod.input_charged = Q(val, unit, dim)
                elif key == "electricity_kwh":
                    mod.electricity_kwh = Q(val, unit, dim)
                elif key == "slag_t":
                    mod.slag = Q(val, unit, dim)
                elif key == "dust_t":
                    mod.dust = Q(val, unit, dim)
                elif key == "scale_t":
                    mod.scale = Q(val, unit, dim)
                elif key == "available_hours":
                    mod.available_hours = Q(val, unit, dim)
                elif key == "running_hours":
                    mod.running_hours = Q(val, unit, dim)
                elif key == "idle_hours":
                    mod.idle_hours = Q(val, unit, dim)
                elif key == "heats":
                    mod.heats = Q(val, unit, dim)
            pd_.modules[m.code] = mod

        if "Site" in wb.sheetnames:
            ws = wb["Site"]
            hmap = header_map(ws)
            for key, label, dim, unit in _SITE_FIELDS:
                j = find(hmap, label, unit)
                if j is None:
                    continue
                val = parse_value(ws.cell(row=row_idx, column=j).value)
                setattr(pd_, key, Q(val, unit, dim))
            for p in _PURCHASED:
                j = find(hmap, f"Purchased: {p.replace('_', ' ')}", "t")
                if j is not None:
                    val = parse_value(ws.cell(row=row_idx, column=j).value)
                    if val is not None:
                        pd_.purchased[p] = Q(val)
            j = find(hmap, "Inbound road transport", "t-km")
            if j is not None:
                val = parse_value(ws.cell(row=row_idx, column=j).value)
                if val is not None:
                    pd_.transport_tkm["road"] = Q(val, "no", "count")

        if "Prices" in wb.sheetnames:
            ws = wb["Prices"]
            hmap = header_map(ws)
            for key, label, _dim, unit in [
                    ("grid_tariff", "Grid tariff", None, "INR/kWh"),
                    ("diesel", "Diesel", None, "INR/L"),
                    ("png", "PNG", None, "INR/kg"),
                    ("scrap", "Scrap", None, "INR/t"),
                    ("billet", "Billet purchase", None, "INR/t"),
                    ("product", "Finished product sale", None, "INR/t")]:
                j = find(hmap, label, unit)
                if j is not None:
                    val = parse_value(ws.cell(row=row_idx, column=j).value)
                    if val is not None:
                        pd_.prices[key] = val

        periods.append(pd_)

    cfg = PlantConfig(name=str(name), route_code=route.code, cluster=str(cluster),
                      state=str(state), financial_year=str(fy))
    return PlantData(config=cfg, periods=periods)


def write_results(path: str | Path, plant: PlantData, result, quality) -> Path:
    """Export results, contribution, KPIs, quality log and factor provenance."""
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, rows, widths=None):
        ws = wb.create_sheet(name[:31])
        for i, row in enumerate(rows, start=1):
            for j, v in enumerate(row, start=1):
                c = ws.cell(row=i, column=j, value=v)
                if i == 1:
                    c.fill = _HDR
                    c.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
                else:
                    c.font = Font(name="Arial", size=10)
        for j, w in enumerate(widths or [], start=1):
            ws.column_dimensions[get_column_letter(j)].width = w
        return ws

    s = result.summary()
    sheet("Summary", [["Item", "Value"]] + [[k, v] for k, v in s.items()], [34, 46])

    sheet("Monthly", [["Month", "Scope 1", "Scope 2 location", "Scope 2 market",
                       "Scope 3", "Total tCO2e", "Intensity tCO2e/t", "Product t",
                       "Energy GJ", "Electricity kWh"]] +
          [[p.period, round(p.scope1, 1), round(p.scope2_location, 1),
            round(p.scope2_market, 1), round(p.scope3, 1), round(p.total, 1),
            p.kpis.get("ghg_intensity"), p.kpis.get("final_product_t"),
            round(p.energy_gj, 1), round(p.electricity_kwh)] for p in result.periods],
          [10] + [16] * 9)

    contrib = result.contribution()
    total = sum(contrib.values()) or 1
    sheet("Contribution", [["Source", "tCO2e per year", "Share %"]] +
          [[k, round(v, 1), round(v / total * 100, 2)] for k, v in contrib.items()],
          [42, 18, 12])

    kpi_names = sorted({k for p in result.periods for k in p.kpis})
    sheet("KPIs", [["KPI"] + [p.period for p in result.periods]] +
          [[k] + [p.kpis.get(k) for p in result.periods] for k in kpi_names],
          [34] + [11] * 12)

    sheet("Data quality", [["Severity", "Period", "Module", "Issue", "Suggested fix"]] +
          [[r["severity"], r["period"], r["module"], r["issue"], r["suggested_fix"]]
           for r in quality.to_records()], [12, 10, 14, 66, 56])

    from .factors import FactorSet
    fx = FactorSet(gwp_set=result.gwp_set)
    sheet("Factors", [["Key", "Value", "Unit", "Source", "Vintage", "Tier",
                       "Uncertainty", "Note"]] +
          [[r["key"], r["value"], r["unit"], r["source"], r["vintage"],
            r["tier"], r["uncertainty"], r["note"]] for r in fx.to_records()],
          [26, 12, 14, 12, 12, 7, 12, 60])

    path = Path(path)
    wb.save(path)
    return path
