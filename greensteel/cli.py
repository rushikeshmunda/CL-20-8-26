"""
Command-line interface.

    python -m greensteel routes
    python -m greensteel template R1 --out pack.xlsx --plant "Shree Steel"
    python -m greensteel run pack.xlsx --out results.xlsx
    python -m greensteel demo R1

Every run prints the factor library version, GWP set and methodology
choices, so a printed result can be traced back to how it was produced.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .engine import calculate_plant
from .excel_io import read_workbook, write_results, write_template
from .lcc import (AUD_MARKET, EconomicAssumptions, INR, SolarAssumptions, solar_sweep)
from .quality import Severity, validate
from .routes import ROUTES, build_route, route_summary
from .sensitivity import monte_carlo, report_precision, tornado


def _print_report(plant, result, quality, currency=INR, quick=False):
    s = result.summary()
    w = 78
    print("=" * w)
    print(f"  {s['plant'] or 'Unnamed plant'}   |   {s['route']}: {s['route_label']}")
    print("=" * w)
    print(f"  Engine {__version__} · factor library {s['factors_version']} · GWP {s['gwp_set']}")
    print(f"  Methodology: scrap {plant.config.scrap_approach}, "
          f"{plant.config.consolidation.replace('_', ' ')}")
    print("-" * w)
    print(f"  Scope 1 (on site)          {s['scope1_tco2e']:>14,.1f}  t CO2e")
    print(f"  Scope 2 (grid, location)   {s['scope2_location_tco2e']:>14,.1f}  t CO2e")
    print(f"  Scope 2 (market based)     {s['scope2_market_tco2e']:>14,.1f}  t CO2e")
    print(f"  Scope 3 (upstream)         {s['scope3_tco2e']:>14,.1f}  t CO2e")
    print(f"  {'TOTAL':<26} {s['total_tco2e']:>14,.1f}  t CO2e")
    if s["biogenic_co2_t"]:
        print(f"  Biogenic CO2 (memo item)   {s['biogenic_co2_t']:>14,.1f}  t")
    print("-" * w)
    prod = s["final_product_t"]
    print(f"  Final product              {prod:>14,.0f}  t" if prod else
          "  Final product                        n.a.")

    if not quick:
        mc = monte_carlo(plant, n=200)
        rel = mc.summary()["relative_uncertainty_pct"] / 100
        print(f"  Intensity                  "
              f"{report_precision(s['intensity_tco2e_per_t'], rel):>14}  t CO2e/t")
        print(f"    (90% interval from {mc.n} Monte Carlo runs on factor uncertainty)")
    else:
        print(f"  Intensity                  {s['intensity_tco2e_per_t']:>14}  t CO2e/t")

    print("-" * w)
    print("  CONTRIBUTION (top sources)")
    total = result.total or 1
    for k, v in list(result.contribution().items())[:8]:
        print(f"    {k:<40} {v:>10,.0f}  {v / total * 100:5.1f}%")

    print("-" * w)
    print(f"  DATA QUALITY   completeness {quality.completeness_pct:.0f}%   "
          f"issues: {len(quality.issues)}")
    for sev in (Severity.CRITICAL, Severity.HIGH):
        items = quality.by_severity(sev)
        if items:
            print(f"    {sev.value.upper()} ({len(items)}):")
            seen = set()
            for i in items:
                key = i.message[:60]
                if key in seen:
                    continue
                seen.add(key)
                print(f"      [{i.period} {i.module}] {i.message}")
                if i.fix:
                    print(f"          fix: {i.fix}")
                if len(seen) >= 5:
                    print(f"      ... and {len(items) - 5} more")
                    break

    if not quick:
        print("-" * w)
        print("  SENSITIVITY (one at a time, +/-20%, LOCAL method)")
        t = tornado(plant)
        for r in t.top(5):
            print(f"    {r.parameter:<40} swing {r.swing_pct:5.1f}%")
    print("=" * w)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="greensteel",
                                 description="MSME steel footprint engine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("routes", help="list production routes")

    t = sub.add_parser("template", help="write a route-specific data pack")
    t.add_argument("route")
    t.add_argument("--out", default="greensteel_pack.xlsx")
    t.add_argument("--plant", default="")
    t.add_argument("--extra", nargs="*", default=[])

    r = sub.add_parser("run", help="calculate from a filled pack")
    r.add_argument("workbook")
    r.add_argument("--out", default="")
    r.add_argument("--route", default=None)
    r.add_argument("--aud", action="store_true", help="show money in AUD")
    r.add_argument("--json", action="store_true")

    d = sub.add_parser("demo", help="run a synthetic demonstration plant")
    d.add_argument("route", nargs="?", default="R1")
    d.add_argument("--out", default="")

    a = ap.parse_args(argv)

    if a.cmd == "routes":
        print(f"{'code':<5} {'rolling':<9} route")
        print("-" * 92)
        for r_ in route_summary():
            print(f"{r_['code']:<5} {r_['rolling_mode']:<9} {r_['label']}")
            print(f"{'':<15}modules: {r_['modules']}")
            print(f"{'':<15}feed: {r_['feedstock']}   ->   {r_['products']}")
        return 0

    if a.cmd == "template":
        p = write_template(a.out, a.route, a.plant, a.extra)
        route = build_route(a.route, a.extra)
        print(f"Template written: {p}")
        print(f"Route {route.code}: {route.label}")
        print(f"Sheets: {', '.join(route.modules)}, Site, Prices, Plant")
        return 0

    if a.cmd in ("run", "demo"):
        if a.cmd == "demo":
            from .demo import demo_plant
            plant = demo_plant(a.route)
            print(f"[demonstration data - synthetic, not measurements]\n")
        else:
            plant = read_workbook(a.workbook, a.route)

        result = calculate_plant(plant)
        quality = validate(plant, result, build_route(plant.config.route_code,
                                                     plant.config.extra_modules))
        if getattr(a, "json", False):
            print(json.dumps({"summary": result.summary(),
                              "contribution": result.contribution(),
                              "quality": quality.to_records()}, indent=2, default=str))
            return 0

        cur = AUD_MARKET if getattr(a, "aud", False) else INR
        _print_report(plant, result, quality, cur)

        if a.out:
            p = write_results(a.out, plant, result, quality)
            print(f"\nResults written: {p}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
