"""
Emissions calculation engine.

Method
------
Scope 1 = fuel combustion + carbon MASS BALANCE + flux calcination
Scope 2 = purchased grid electricity (location-based and market-based)
Scope 3 = upstream of purchased materials, fuels, T&D losses, transport

The carbon term is a MASS BALANCE, not a factor multiplication:

    CO2_carbon = (C_in - C_out) * 44/12

    C_in  = scrap, returns, DRI, pig iron, hot metal, ferro-alloys,
            carburiser and consumed electrodes
    C_out = carbon retained in liquid steel, entrained in slag, and in dust

Charging all input carbon as oxidised (a common error when the reference
workbook's "carbon retained in product" credit is dropped) over-states
Scope 1 substantially: most of that carbon leaves dissolved in the steel.

Everything returns None rather than 0 when the inputs required for a
quantity are missing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .factors import CO2_PER_C, FactorSet, DEFAULT_FACTORS, FUEL_FAMILY
from .routes import MODULES, Route, ROUTES, build_route
from .schema import PeriodData, PlantData, ModulePeriodData

# Fuels whose quantity is a mass in tonnes vs volume in litres vs gas in kg
_FUEL_UNIT_BASIS = {
    "coal": "t", "coke": "t", "petcoke": "t", "biomass": "t", "biochar": "t",
    "fo": "L", "lshs": "L", "diesel": "L",
    "png": "kg", "lng": "kg", "lpg": "kg", "producer_gas": "Nm3",
}

# NCV key and the multiplier that turns (quantity x NCV) into Gcal
_NCV_KEY = {
    "coal": ("ncv_coal", 1e-3),          # t * kcal/kg -> Gcal  (t*1000kg * kcal/kg /1e6)
    "coke": ("ncv_coke", 1e-3),
    "petcoke": ("ncv_petcoke", 1e-3),
    "biomass": ("ncv_biomass", 1e-3),
    "biochar": ("ncv_biochar", 1e-3),
    "fo": ("ncv_fo", 1e-6),              # L * kcal/L -> Gcal
    "lshs": ("ncv_lshs", 1e-6),
    "diesel": ("ncv_diesel", 1e-6),
    "png": ("ncv_png", 1e-6),            # kg * kcal/kg -> Gcal
    "lng": ("ncv_lng", 1e-6),
    "lpg": ("ncv_lpg", 1e-6),
    "producer_gas": ("ncv_producer_gas", 1e-6),
}

# Materials that carry carbon into the melt, and their carbon-content factor key
_CARBON_IN = {
    "scrap": "c_scrap", "return_scrap": "c_return_scrap", "dri": "c_dri",
    "hbi": "c_hbi", "pig_iron": "c_pig_iron", "hot_metal": "c_hot_metal",
    "carburiser": "c_carburiser", "electrode": "c_electrode",
    "ferro_alloy": "c_ferro_alloy",
}

# Upstream (Scope 3) factor key per purchased material
_UPSTREAM_KEY = {
    "scrap": "up_scrap", "dri": "up_dri_coal", "hbi": "up_dri_coal",
    "pig_iron": "up_pig_iron", "hot_metal": "up_pig_iron",
    "billet": "up_billet_generic", "bloom": "up_billet_generic",
    "ingot": "up_ingot", "slab": "up_billet_generic",
    "hr_coil": "up_hr_coil", "wire_rod": "up_wire_rod",
    "ferro_alloy": "up_ferro_alloy_blend", "electrode": "up_electrode",
    "carburiser": "up_carburiser", "calcined_lime": "up_lime",
    "limestone": "up_limestone_raw", "dolomite": "up_limestone_raw",
    "refractory": "up_refractory", "oxygen": "up_oxygen",
    "nitrogen_argon": "up_nitrogen_argon", "zinc": "up_zinc",
}

_FUEL_UPSTREAM = {
    "diesel": ("up_diesel", 1e-3),   # L -> kL
    "fo": ("up_fo", 1e-3),
    "lshs": ("up_fo", 1e-3),
    "coal": ("up_coal", 1.0),        # t
    "png": ("up_png", 1e-3),         # kg -> t
    "lng": ("up_png", 1e-3),
    "lpg": ("up_lpg", 1e-3),
}


def _d(a: Optional[float], b: Optional[float]) -> Optional[float]:
    """Safe divide: None if either side missing or denominator zero."""
    if a is None or b is None or b == 0:
        return None
    return a / b


@dataclass
class CarbonBalance:
    """Audit trail of the melting carbon mass balance."""
    c_in: float = 0.0
    c_in_detail: Dict[str, float] = field(default_factory=dict)
    c_out_steel: float = 0.0
    c_out_slag: float = 0.0
    c_out_dust: float = 0.0
    oxidised: float = 0.0
    co2: float = 0.0
    closed: bool = True
    warning: str = ""

    @property
    def c_out(self) -> float:
        return self.c_out_steel + self.c_out_slag + self.c_out_dust


@dataclass
class PeriodResult:
    period: str
    scope1: float = 0.0
    scope2_location: float = 0.0
    scope2_market: float = 0.0
    scope3: float = 0.0
    biogenic_co2: float = 0.0
    scope1_detail: Dict[str, float] = field(default_factory=dict)
    scope3_detail: Dict[str, float] = field(default_factory=dict)
    carbon_balance: Optional[CarbonBalance] = None
    production: Dict[str, Optional[float]] = field(default_factory=dict)
    energy_gj: float = 0.0
    electricity_kwh: float = 0.0
    kpis: Dict[str, Optional[float]] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    @property
    def total(self) -> float:
        return self.scope1 + self.scope2_location + self.scope3

    @property
    def total_market(self) -> float:
        return self.scope1 + self.scope2_market + self.scope3


# --------------------------------------------------------------------------
# component calculations
# --------------------------------------------------------------------------
def fuel_energy_gcal(fuel: str, qty: float, fx: FactorSet) -> float:
    """Quantity in its native unit -> Gcal (NCV basis)."""
    if fuel not in _NCV_KEY or qty is None:
        return 0.0
    key, mult = _NCV_KEY[fuel]
    return qty * fx[key] * mult


def fuel_combustion_co2e(fuel: str, qty: float, fx: FactorSet,
                         include_ch4_n2o: bool = True) -> tuple[float, float]:
    """
    Returns (fossil CO2e tonnes, biogenic CO2 tonnes).
    Biogenic CO2 is reported separately, never netted into the fossil total.
    """
    gcal = fuel_energy_gcal(fuel, qty, fx)
    if gcal == 0:
        return 0.0, 0.0
    biogenic = 0.0
    if fuel in ("biomass", "biochar"):
        biogenic = gcal * fx.get(f"bio_{fuel}", 0.0)
        co2 = 0.0
    else:
        co2 = gcal * fx[f"ef_{fuel}"]
    co2e = co2
    if include_ch4_n2o:
        fam = FUEL_FAMILY.get(fuel, "gas")
        ch4_t = gcal * fx[f"ch4_{fam}"] / 1000.0
        n2o_t = gcal * fx[f"n2o_{fam}"] / 1000.0
        co2e += ch4_t * fx.gwp("CH4") + n2o_t * fx.gwp("N2O")
    return co2e, biogenic


def carbon_mass_balance(mod: ModulePeriodData, fx: FactorSet) -> CarbonBalance:
    """
    CO2 from carbon oxidised in melting = (C_in - C_out) * 44/12.

    C_out uses the product carbon from the mill test certificate when the
    plant supplies it, otherwise the grade default.
    """
    cb = CarbonBalance()
    for mat, key in _CARBON_IN.items():
        qty = mod.material(mat)
        if qty:
            c = qty * fx[key] / 100.0
            cb.c_in += c
            cb.c_in_detail[mat] = c

    steel = mod.production.canonical()
    if steel:
        c_pct = mod.c_pct_product if mod.c_pct_product is not None else fx["c_liquid_steel"]
        cb.c_out_steel = steel * c_pct / 100.0
    slag = mod.slag.canonical()
    if slag:
        cb.c_out_slag = slag * fx["c_slag"] / 100.0
    dust = mod.dust.canonical()
    if dust:
        cb.c_out_dust = dust * fx["c_dust"] / 100.0

    cb.oxidised = cb.c_in - cb.c_out
    if cb.oxidised < 0:
        cb.closed = False
        cb.warning = (
            f"Carbon balance does not close: outputs exceed inputs by "
            f"{abs(cb.oxidised):.2f} t C. Check carburiser (often unrecorded), "
            f"product carbon %, or slag tonnage. Oxidised carbon floored at zero."
        )
        cb.oxidised = 0.0
    cb.co2 = cb.oxidised * CO2_PER_C
    return cb


def flux_calcination_co2(mod: ModulePeriodData, fx: FactorSet) -> float:
    return (mod.material("limestone") * fx["ef_limestone"]
            + mod.material("dolomite") * fx["ef_dolomite"])


# --------------------------------------------------------------------------
# period calculation
# --------------------------------------------------------------------------
def calculate_period(period: PeriodData, route: Route,
                     fx: FactorSet = DEFAULT_FACTORS,
                     include_ch4_n2o: bool = True,
                     include_transport: bool = True) -> PeriodResult:
    res = PeriodResult(period=period.period)
    s1: Dict[str, float] = {}
    s3: Dict[str, float] = {}

    # ---- Scope 1: fuel combustion across every module --------------------
    total_gcal = 0.0
    for code, mod in period.modules.items():
        for fuel, q in mod.fuels.items():
            qty = q.or_zero()
            if not qty:
                continue
            co2e, bio = fuel_combustion_co2e(fuel, qty, fx, include_ch4_n2o)
            if co2e:
                s1[f"fuel_{fuel}"] = s1.get(f"fuel_{fuel}", 0.0) + co2e
            res.biogenic_co2 += bio
            total_gcal += fuel_energy_gcal(fuel, qty, fx)

    # DG generation burns diesel recorded as a module fuel; nothing extra here.

    # ---- Scope 1: carbon mass balance in melting modules -----------------
    for code, mod in period.modules.items():
        kind = MODULES[code].kind if code in MODULES else ""
        if kind != "MELTING":
            continue
        cb = carbon_mass_balance(mod, fx)
        res.carbon_balance = cb
        if cb.co2:
            s1["carbon_oxidised"] = s1.get("carbon_oxidised", 0.0) + cb.co2
        if cb.warning:
            res.warnings.append(f"[{code}] {cb.warning}")

    # ---- Scope 1: flux calcination (any module) --------------------------
    for code, mod in period.modules.items():
        flux = flux_calcination_co2(mod, fx)
        if flux:
            s1["flux_calcination"] = s1.get("flux_calcination", 0.0) + flux

    res.scope1 = sum(s1.values())
    res.scope1_detail = s1

    # ---- Scope 2 ---------------------------------------------------------
    grid = period.grid_import_kwh.canonical() or 0.0
    grid = max(grid, 0.0)                       # export handled separately
    solar = period.solar_kwh.canonical() or 0.0
    dg = period.dg_kwh.canonical() or 0.0
    res.electricity_kwh = grid + solar + dg
    res.scope2_location = grid / 1000.0 * fx["grid_ef"]
    # market-based: on-site renewables count as zero ONLY if attributes retained
    if period.renewable_attributes_retained:
        res.scope2_market = res.scope2_location
    else:
        res.scope2_market = (grid + solar) / 1000.0 * fx["grid_ef"]
        res.warnings.append(
            "Renewable attributes (RECs) are sold, so on-site solar cannot be "
            "claimed as zero-carbon in the market-based figure.")

    # ---- Scope 3 ---------------------------------------------------------
    # purchased materials declared at plant level
    for mat, q in period.purchased.items():
        qty = q.or_zero()
        if not qty:
            continue
        key = _UPSTREAM_KEY.get(mat)
        if key and key in fx:
            s3[f"purchased_{mat}"] = s3.get(f"purchased_{mat}", 0.0) + qty * fx[key]
    # materials consumed in modules that were bought in (not made on site)
    for code, mod in period.modules.items():
        for mat, q in mod.materials.items():
            if mat == "return_scrap":         # internal recirculation, no upstream
                continue
            qty = q.or_zero()
            if not qty:
                continue
            key = _UPSTREAM_KEY.get(mat)
            if key and key in fx:
                s3[f"input_{mat}"] = s3.get(f"input_{mat}", 0.0) + qty * fx[key]
        # fuel upstream
        for fuel, q in mod.fuels.items():
            qty = q.or_zero()
            if not qty or fuel not in _FUEL_UPSTREAM:
                continue
            key, mult = _FUEL_UPSTREAM[fuel]
            s3[f"fuel_upstream_{fuel}"] = s3.get(f"fuel_upstream_{fuel}", 0.0) + qty * mult * fx[key]

    # transmission & distribution losses (GHG Protocol Scope 3 Cat 3)
    if grid:
        loss = fx["grid_td_loss"]
        s3["td_losses"] = grid / 1000.0 * (loss / (1 - loss)) * fx["grid_ef"]

    # transport (Cat 4 / 9)
    if include_transport:
        for mode, q in period.transport_tkm.items():
            tkm = q.value or 0.0
            key = f"tkm_{mode}"
            if tkm and key in fx:
                s3[f"transport_{mode}"] = s3.get(f"transport_{mode}", 0.0) + tkm * fx[key]

    res.scope3 = sum(s3.values())
    res.scope3_detail = s3

    # ---- production and energy ------------------------------------------
    for code, mod in period.modules.items():
        p = mod.production.canonical()
        if p is not None:
            res.production[code] = p
    res.energy_gj = total_gcal * 4.1868 + res.electricity_kwh * 0.0036

    res.kpis = _period_kpis(period, route, res, fx)
    return res


def _final_product_t(period: PeriodData, route: Route) -> Optional[float]:
    """Tonnes of the route's final saleable product."""
    order = ["DOWNSTREAM", "ROLLING", "FINISHING", "CASTING", "REFINING", "MELTING"]
    for kind in order:
        codes = [c for c in period.modules if c in MODULES and MODULES[c].kind == kind]
        if not codes:
            continue
        vals = [period.modules[c].production.canonical() for c in codes]
        vals = [v for v in vals if v is not None]
        if vals:
            # FINISHING (e.g. quenching) reprocesses rolled steel; do not add
            if kind == "FINISHING":
                continue
            return sum(vals)
    return None


def _period_kpis(period: PeriodData, route: Route, res: PeriodResult,
                 fx: FactorSet) -> Dict[str, Optional[float]]:
    k: Dict[str, Optional[float]] = {}
    prod = _final_product_t(period, route)
    k["final_product_t"] = prod
    k["ghg_intensity"] = _d(res.total, prod)
    k["energy_intensity_gj_t"] = _d(res.energy_gj, prod)

    # melting
    for code, mod in period.modules.items():
        if code not in MODULES:
            continue
        kind = MODULES[code].kind
        if kind == "MELTING":
            ls = mod.production.canonical()
            k["liquid_steel_t"] = ls
            k["melting_sec_kwh_t"] = _d(mod.electricity_kwh.canonical(), ls)
            fresh = sum(mod.material(m) for m in
                        ("scrap", "dri", "hbi", "pig_iron", "hot_metal", "ferro_alloy"))
            k["metallic_yield_pct"] = _d(ls, fresh) and _d(ls, fresh) * 100
            k["internal_return_pct"] = _d(mod.material("return_scrap"), fresh) and \
                _d(mod.material("return_scrap"), fresh) * 100
            charge = fresh + mod.material("return_scrap")
            dri_share = _d(mod.material("dri") + mod.material("hbi"), charge)
            k["dri_share_pct"] = dri_share * 100 if dri_share is not None else None
            k["slag_kg_t"] = (_d(mod.slag.canonical(), ls) or 0) * 1000 \
                if mod.slag.canonical() is not None and ls else None
            k["heat_size_t"] = _d(ls, mod.heats.canonical())
        elif kind == "CASTING":
            k["cast_t"] = mod.production.canonical()
            k["casting_yield_pct"] = _d(mod.production.canonical(),
                                        mod.input_charged.canonical())
            if k["casting_yield_pct"] is not None:
                k["casting_yield_pct"] *= 100
        elif kind == "REHEATING":
            charged = mod.input_charged.canonical()
            gcal = sum(fuel_energy_gcal(f, q.or_zero(), fx) for f, q in mod.fuels.items())
            k["reheat_mcal_t"] = _d(gcal * 1000, charged)
            k["reheat_idle_share_pct"] = None
            ih, rh = mod.idle_hours.canonical(), mod.running_hours.canonical()
            if ih is not None and rh:
                k["reheat_idle_share_pct"] = ih / (ih + rh) * 100
        elif kind == "ROLLING":
            out = mod.production.canonical()
            charged = mod.input_charged.canonical()
            k["rolling_yield_pct"] = (_d(out, charged) or 0) * 100 if _d(out, charged) else None
            k["rolling_sec_kwh_t"] = _d(mod.electricity_kwh.canonical(), out)
            sc = mod.scale.canonical()
            k["scale_loss_pct"] = (_d(sc, charged) or 0) * 100 if _d(sc, charged) else None
            # by-difference loss = scale + crop ends + cobbles; pit collection
            # under-reports scale alone, so both are reported
            if out is not None and charged:
                k["rolling_loss_by_difference_pct"] = (charged - out) / charged * 100
            ah, rh = mod.available_hours.canonical(), mod.running_hours.canonical()
            k["mill_utilisation_pct"] = (_d(rh, ah) or 0) * 100 if _d(rh, ah) else None

    # water
    wi = period.water_intake_m3.canonical()
    k["water_intensity_m3_t"] = _d(wi, prod)
    k["water_recycled_pct"] = (_d(period.water_recycled_m3.canonical(), wi) or 0) * 100 \
        if _d(period.water_recycled_m3.canonical(), wi) else None
    # renewable share
    tot_e = res.electricity_kwh
    k["renewable_share_pct"] = (_d(period.solar_kwh.canonical(), tot_e) or 0) * 100 \
        if _d(period.solar_kwh.canonical(), tot_e) else None
    return k


# --------------------------------------------------------------------------
# plant-level
# --------------------------------------------------------------------------
@dataclass
class PlantResult:
    config: object
    route: Route
    periods: List[PeriodResult]
    factors_version: str
    gwp_set: str

    @property
    def scope1(self) -> float:
        return sum(p.scope1 for p in self.periods)

    @property
    def scope2_location(self) -> float:
        return sum(p.scope2_location for p in self.periods)

    @property
    def scope2_market(self) -> float:
        return sum(p.scope2_market for p in self.periods)

    @property
    def scope3(self) -> float:
        return sum(p.scope3 for p in self.periods)

    @property
    def biogenic_co2(self) -> float:
        return sum(p.biogenic_co2 for p in self.periods)

    @property
    def total(self) -> float:
        return self.scope1 + self.scope2_location + self.scope3

    @property
    def final_product_t(self) -> Optional[float]:
        vals = [p.kpis.get("final_product_t") for p in self.periods]
        vals = [v for v in vals if v is not None]
        return sum(vals) if vals else None

    @property
    def intensity(self) -> Optional[float]:
        return _d(self.total, self.final_product_t)

    def contribution(self) -> Dict[str, float]:
        """Every emission source, annual tonnes, sorted descending."""
        out: Dict[str, float] = {}
        for p in self.periods:
            for k, v in p.scope1_detail.items():
                out[f"S1 {k}"] = out.get(f"S1 {k}", 0.0) + v
            for k, v in p.scope3_detail.items():
                out[f"S3 {k}"] = out.get(f"S3 {k}", 0.0) + v
        if self.scope2_location:
            out["S2 grid electricity"] = self.scope2_location
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    def kpi_series(self, name: str) -> List[Optional[float]]:
        return [p.kpis.get(name) for p in self.periods]

    def warnings(self) -> List[str]:
        return [f"{p.period}: {w}" for p in self.periods for w in p.warnings]

    def summary(self) -> Dict[str, object]:
        return {
            "plant": getattr(self.config, "name", ""),
            "route": self.route.code,
            "route_label": self.route.label,
            "gwp_set": self.gwp_set,
            "factors_version": self.factors_version,
            "scope1_tco2e": round(self.scope1, 1),
            "scope2_location_tco2e": round(self.scope2_location, 1),
            "scope2_market_tco2e": round(self.scope2_market, 1),
            "scope3_tco2e": round(self.scope3, 1),
            "biogenic_co2_t": round(self.biogenic_co2, 1),
            "total_tco2e": round(self.total, 1),
            "final_product_t": self.final_product_t,
            "intensity_tco2e_per_t": round(self.intensity, 3) if self.intensity else None,
        }


def calculate_plant(plant: PlantData, fx: FactorSet | None = None) -> PlantResult:
    cfg = plant.config
    fx = fx or FactorSet(gwp_set=cfg.gwp_set)
    route = build_route(cfg.route_code, cfg.extra_modules)
    periods = [
        calculate_period(p, route, fx, cfg.include_ch4_n2o, cfg.include_transport)
        for p in plant.periods
    ]
    return PlantResult(cfg, route, periods, fx.LIBRARY_VERSION, fx.gwp_set)
