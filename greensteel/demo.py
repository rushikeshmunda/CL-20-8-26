"""
Synthetic demonstration plants, one per route family.

These exercise the engine and give the interface something to show before
real data arrives. They are ILLUSTRATIVE ONLY: representative in magnitude,
but not measurements. No figure from them belongs in a report as a finding.
"""
from __future__ import annotations

from typing import List

from .schema import (PlantConfig, PlantData, PeriodData, ModulePeriodData, Q,
                     Provenance)

MONTHS = ["Apr", "May", "Jun", "Jul", "Aug", "Sep",
          "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]

_LS = [4180, 4250, 4020, 3850, 3780, 3950, 4150, 4320, 4400, 4280, 4050, 4230]
_SOLAR_MWH = [186, 198, 172, 138, 132, 148, 168, 172, 158, 152, 176, 196]


def _melting_module(code: str, ls: float, with_electrodes: bool = False) -> ModulePeriodData:
    """Charge mix for a scrap-fed furnace, including carburiser."""
    fresh = ls / 0.92                       # metallic yield ~92 % on fresh input
    scrap = fresh * 0.885
    dri = fresh * 0.10
    ferro = fresh * 0.011
    returns = fresh * 0.045                 # internal recirculation
    m = ModulePeriodData(
        module_code=code,
        production=Q(round(ls, 1)),
        input_charged=Q(round(fresh + returns, 1)),
        electricity_kwh=Q(round(ls * (655 + 3.5 * 10)), "kWh", "energy_kWh"),
        slag=Q(round(ls * 0.022, 1)),       # 22 kg/t - realistic for induction melting
        dust=Q(round(ls * 0.008, 2)),
        c_pct_product=0.22,                 # from mill test certificate
        heats=Q(round(ls / 8.2), "no", "count"),
        available_hours=Q(720, "h", "hours"),
        running_hours=Q(648, "h", "hours"),
        materials={
            "scrap": Q(round(scrap, 1)),
            "return_scrap": Q(round(returns, 1)),
            "dri": Q(round(dri, 1)),
            "ferro_alloy": Q(round(ferro, 2)),
            "carburiser": Q(round(ls * 0.009, 2)),      # 9 kg/t
            "limestone": Q(round(ls * 0.010, 2)),
            "dolomite": Q(round(ls * 0.004, 2)),
            "refractory": Q(round(ls * 0.012, 2)),
        },
    )
    if with_electrodes:
        m.materials["electrode"] = Q(round(ls * 0.0022, 3))
        m.materials["oxygen"] = Q(round(ls * 0.030, 2))
        m.fuels["png"] = Q(round(ls * 4.0), "kg", "gas")
    return m


def demo_plant(route_code: str = "R1", name: str = "Demo Plant",
               cluster: str = "Raipur") -> PlantData:
    """Build a twelve-month synthetic plant for the given route."""
    cfg = PlantConfig(name=name, route_code=route_code, cluster=cluster,
                      state="Chhattisgarh", financial_year="FY 2025-26",
                      extra_modules=["DG", "SOLAR"],
                      notes="Synthetic demonstration data - not measurements.")
    periods: List[PeriodData] = []

    for i, mon in enumerate(MONTHS):
        ls = _LS[i]
        mods = {}

        if route_code in ("R1", "R2", "R4", "R9"):
            mods["IF"] = _melting_module("IF", ls)
        elif route_code in ("R6", "R7", "R8"):
            mods["EAF"] = _melting_module("EAF", ls, with_electrodes=True)

        if route_code in ("R7", "R9"):
            code = "LRF"
            mods[code] = ModulePeriodData(
                module_code=code, production=Q(round(ls * 0.995, 1)),
                input_charged=Q(round(ls, 1)),
                electricity_kwh=Q(round(ls * 45), "kWh", "energy_kWh"),
                materials={"ferro_alloy": Q(round(ls * 0.006, 2)),
                           "electrode": Q(round(ls * 0.0012, 3)),
                           "calcined_lime": Q(round(ls * 0.008, 2))})

        # casting
        cast_in = ls * (0.995 if route_code in ("R7", "R9") else 1.0)
        if route_code == "R5":
            billet = cast_in * 0.90
            mods["INGOT"] = ModulePeriodData(
                module_code="INGOT", production=Q(round(billet, 1)),
                input_charged=Q(round(cast_in, 1)),
                electricity_kwh=Q(round(billet * 22), "kWh", "energy_kWh"))
        elif route_code not in ("R3", "R10", "R11", "R12"):
            ccm = "CCM_BLOOM" if route_code in ("R7", "R8") else "CCM_BILLET"
            billet = cast_in * 0.968
            mods[ccm] = ModulePeriodData(
                module_code=ccm, production=Q(round(billet, 1)),
                input_charged=Q(round(cast_in, 1)),
                electricity_kwh=Q(round(billet * 16), "kWh", "energy_kWh"),
                materials={"nitrogen_argon": Q(round(billet * 0.0004, 3))},
                fuels={"lpg": Q(round(billet * 0.45), "kg", "gas")})
        else:
            billet = 0.0

        # purchased semis for the re-rolling routes
        purchased = {}
        if route_code in ("R3", "R5"):
            bought = [2100, 2050, 1980, 1900, 1870, 1960, 2080, 2150, 2200, 2120, 2010, 2090][i]
            purchased["billet" if route_code == "R3" else "ingot"] = Q(bought)
            charged = bought
        elif route_code in ("R10", "R11"):
            bought = 1800 + (i % 4) * 60
            purchased["hr_coil"] = Q(bought)
            charged = bought
        elif route_code == "R12":
            bought = 900 + (i % 3) * 40
            purchased["wire_rod"] = Q(bought)
            purchased["zinc"] = Q(round(bought * 0.05, 1))
            charged = bought
        else:
            charged = billet

        # reheating
        rh_code = {"R5": "SOAKING_PIT", "R6": "RHF_WALKING", "R7": "RHF_WALKING",
                   "R8": "RHF_WALKING", "R10": "RHF_WALKING"}.get(route_code, "RHF_PUSHER")
        if route_code in ("R1", "R3", "R5", "R6", "R7", "R8", "R9", "R10"):
            mods[rh_code] = ModulePeriodData(
                module_code=rh_code,
                input_charged=Q(round(charged, 1)),
                production=Q(round(charged, 1)),
                running_hours=Q(520, "h", "hours"), idle_hours=Q(96, "h", "hours"),
                fuels={"png": Q(round(charged * 26.5), "kg", "gas")})

        # rolling
        mill = {"R7": "MILL_SECTION", "R8": "MILL_BAR", "R9": "MILL_WIRE",
                "R10": "MILL_STRIP", "R11": "CRM", "R3": "MILL_BAR",
                "R5": "MILL_BAR"}.get(route_code, "MILL_TMT")
        if route_code != "R12":
            rolled = charged * 0.962
            mods[mill] = ModulePeriodData(
                module_code=mill, production=Q(round(rolled, 1)),
                input_charged=Q(round(charged, 1)),
                electricity_kwh=Q(round(rolled * 118), "kWh", "energy_kWh"),
                scale=Q(round(charged * 0.0148, 2)),
                available_hours=Q(650, "h", "hours"), running_hours=Q(536, "h", "hours"))
            if route_code == "R11":
                mods[mill].materials["hr_coil"] = Q(round(charged, 1))
        else:
            rolled = charged * 0.97
            mods["WIRE_DRAW"] = ModulePeriodData(
                module_code="WIRE_DRAW", production=Q(round(rolled, 1)),
                input_charged=Q(round(charged, 1)),
                electricity_kwh=Q(round(rolled * 145), "kWh", "energy_kWh"),
                materials={"wire_rod": Q(round(charged, 1))})
            mods["GALV"] = ModulePeriodData(
                module_code="GALV", production=Q(round(rolled * 0.99, 1)),
                input_charged=Q(round(rolled, 1)),
                electricity_kwh=Q(round(rolled * 38), "kWh", "energy_kWh"),
                materials={"zinc": Q(round(rolled * 0.05, 2))},
                fuels={"png": Q(round(rolled * 12), "kg", "gas")})

        # DG set fuel
        dg_kwh = 9000 + (i % 3) * 3000
        mods["DG"] = ModulePeriodData(
            module_code="DG", production=Q(dg_kwh, "kWh", "energy_kWh"),
            fuels={"diesel": Q(round(dg_kwh * 0.28), "L", "volume_L")})

        site_kwh = sum((m.electricity_kwh.canonical() or 0) for m in mods.values())
        solar = _SOLAR_MWH[i] * 1000 if route_code in ("R1", "R2", "R6") else 0
        office = 17000
        grid = max(site_kwh + office - solar - dg_kwh, 0)

        pd_ = PeriodData(
            period=mon, modules=mods,
            grid_import_kwh=Q(round(grid), "kWh", "energy_kWh"),
            solar_kwh=Q(solar, "kWh", "energy_kWh"),
            dg_kwh=Q(dg_kwh, "kWh", "energy_kWh"),
            other_kwh=Q(office, "kWh", "energy_kWh"),
            renewable_attributes_retained=True,
            purchased=purchased,
            transport_tkm={"road": Q(round((charged or ls) * 320), "no", "count")},
            water_intake_m3=Q(round((rolled or ls) * 2.1), "m3", "water_m3"),
            water_recycled_m3=Q(round((rolled or ls) * 0.68), "m3", "water_m3"),
            water_effluent_m3=Q(round((rolled or ls) * 0.18), "m3", "water_m3"),
            waste={"slag": Q(round(ls * 0.022, 1)) if "IF" in mods or "EAF" in mods else Q(None),
                   "mill_scale": Q(round((charged or 0) * 0.0148, 2))},
            prices={"grid_tariff": 8.5, "diesel": 92, "png": 55, "scrap": 34000,
                    "billet": 41500, "product": 46500},
        )
        periods.append(pd_)

    return PlantData(config=cfg, periods=periods)
