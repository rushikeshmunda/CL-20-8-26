"""
Emission-factor and fuel-property library.

Every factor carries provenance so a verifier can trace it:
  value, unit, source, vintage, tier (IPCC 1/2/3), uncertainty (relative, +/-)

Tier 1 = published default, Tier 2 = country/technology specific,
Tier 3 = site specific (measured). Replace defaults with Tier 3 values
via `FactorSet.override()` and the tier is downgraded automatically.

Sources
-------
WSA      worldsteel CO2 data collection methodology
ISO14404 ISO 14404-1 / -4 (CO2 intensity, EAF and IF routes)
CEA      Central Electricity Authority CO2 Baseline Database (India)
CCTS     India Carbon Credit Trading Scheme default values
IPCC     IPCC 2006 GL / 2019 Refinement
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, Iterator

CO2_PER_C = 44.0 / 12.0  # 3.6667 - stoichiometric CO2 per unit carbon oxidised


@dataclass(frozen=True)
class Factor:
    """A single factor with full provenance."""
    key: str
    value: float
    unit: str
    source: str
    vintage: str
    tier: int = 1
    uncertainty: float = 0.10  # relative, +/- fraction
    note: str = ""

    def scaled(self, mult: float) -> "Factor":
        return replace(self, value=self.value * mult)


def _f(key, value, unit, source, vintage, tier=1, unc=0.10, note="") -> Factor:
    return Factor(key, value, unit, source, vintage, tier, unc, note)


# --------------------------------------------------------------------------
# Fuel combustion: direct CO2 per unit energy (NCV basis), plus CH4/N2O
# --------------------------------------------------------------------------
_FUEL_CO2 = [
    _f("ef_coal", 0.3980, "tCO2/Gcal", "ISO14404", "2013", 1, 0.10),
    _f("ef_coke", 0.4530, "tCO2/Gcal", "WSA", "2023", 1, 0.08),
    _f("ef_petcoke", 0.4103, "tCO2/Gcal", "WSA", "2023", 1, 0.08),
    _f("ef_fo", 0.3228, "tCO2/Gcal", "WSA", "2023", 1, 0.07),
    _f("ef_lshs", 0.3228, "tCO2/Gcal", "WSA", "2023", 1, 0.07),
    _f("ef_diesel", 0.3102, "tCO2/Gcal", "WSA", "2023", 1, 0.07),
    _f("ef_lpg", 0.2642, "tCO2/Gcal", "WSA", "2023", 1, 0.07),
    _f("ef_png", 0.2349, "tCO2/Gcal", "WSA", "2023", 1, 0.07),
    _f("ef_lng", 0.2349, "tCO2/Gcal", "WSA", "2023", 1, 0.07),
    _f("ef_producer_gas", 0.5070, "tCO2/Gcal", "ISO14404", "2013", 1, 0.20,
       "coal gasifier gas; verify against own gas analysis"),
    _f("ef_biomass", 0.0, "tCO2/Gcal", "IPCC", "2006", 1, 0.0,
       "biogenic CO2 reported separately, not in fossil total"),
    _f("ef_biochar", 0.0, "tCO2/Gcal", "IPCC", "2006", 1, 0.0, "biogenic"),
]

# Biogenic CO2 actually released (reported as a memo item, not in the fossil total)
_BIOGENIC = [
    _f("bio_biomass", 0.3800, "tCO2/Gcal", "IPCC", "2006", 1, 0.20, "memo item"),
    _f("bio_biochar", 0.4100, "tCO2/Gcal", "IPCC", "2006", 1, 0.20, "memo item"),
]

# CH4 and N2O from stationary combustion, kg per Gcal (IPCC defaults converted)
_FUEL_CH4 = [
    _f("ch4_coal", 0.0419, "kgCH4/Gcal", "IPCC", "2006", 1, 0.50),
    _f("ch4_gas", 0.0042, "kgCH4/Gcal", "IPCC", "2006", 1, 0.50),
    _f("ch4_oil", 0.0126, "kgCH4/Gcal", "IPCC", "2006", 1, 0.50),
    _f("ch4_biomass", 1.2560, "kgCH4/Gcal", "IPCC", "2006", 1, 0.60),
]
_FUEL_N2O = [
    _f("n2o_coal", 0.0063, "kgN2O/Gcal", "IPCC", "2006", 1, 0.60),
    _f("n2o_gas", 0.0004, "kgN2O/Gcal", "IPCC", "2006", 1, 0.60),
    _f("n2o_oil", 0.0025, "kgN2O/Gcal", "IPCC", "2006", 1, 0.60),
    _f("n2o_biomass", 0.1674, "kgN2O/Gcal", "IPCC", "2006", 1, 0.70),
]

# Which CH4/N2O family each fuel belongs to
FUEL_FAMILY: Dict[str, str] = {
    "coal": "coal", "coke": "coal", "petcoke": "coal", "producer_gas": "coal",
    "fo": "oil", "lshs": "oil", "diesel": "oil", "lpg": "oil",
    "png": "gas", "lng": "gas",
    "biomass": "biomass", "biochar": "biomass",
}

# --------------------------------------------------------------------------
# Net calorific values (NCV). Lab-tested values should replace these (Tier 3).
# --------------------------------------------------------------------------
_NCV = [
    _f("ncv_coal", 5000.0, "kcal/kg", "IPCC", "2006", 1, 0.20, "Indian non-coking coal varies 3500-6000"),
    _f("ncv_coke", 6500.0, "kcal/kg", "WSA", "2023", 1, 0.10),
    _f("ncv_petcoke", 8200.0, "kcal/kg", "WSA", "2023", 1, 0.10),
    _f("ncv_fo", 9600.0, "kcal/L", "IPCC", "2006", 1, 0.05),
    _f("ncv_lshs", 9600.0, "kcal/L", "IPCC", "2006", 1, 0.05),
    _f("ncv_diesel", 8900.0, "kcal/L", "IPCC", "2006", 1, 0.05, "NCV basis, not GCV"),
    _f("ncv_lpg", 10900.0, "kcal/kg", "IPCC", "2006", 1, 0.05, "NCV basis"),
    _f("ncv_png", 10700.0, "kcal/kg", "IPCC", "2006", 1, 0.07, "NCV basis; ~8600 kcal/SCM"),
    _f("ncv_png_scm", 8600.0, "kcal/SCM", "IPCC", "2006", 1, 0.07),
    _f("ncv_lng", 11400.0, "kcal/kg", "IPCC", "2006", 1, 0.05),
    _f("ncv_producer_gas", 1250.0, "kcal/Nm3", "ISO14404", "2013", 1, 0.25),
    _f("ncv_biomass", 3400.0, "kcal/kg", "IPCC", "2006", 1, 0.25),
    _f("ncv_biochar", 6500.0, "kcal/kg", "IPCC", "2006", 1, 0.20),
]

# --------------------------------------------------------------------------
# Carbon content of materials, mass %. Used in the carbon MASS BALANCE.
# --------------------------------------------------------------------------
_CARBON = [
    _f("c_scrap", 0.25, "%C", "WSA", "2023", 1, 0.40, "mixed steel scrap"),
    _f("c_return_scrap", 0.25, "%C", "WSA", "2023", 1, 0.40, "own runner/riser returns"),
    _f("c_dri", 1.80, "%C", "ISO14404", "2013", 1, 0.30, "coal-based DRI 1.5-2.5"),
    _f("c_hbi", 1.50, "%C", "ISO14404", "2013", 1, 0.30),
    _f("c_pig_iron", 4.20, "%C", "WSA", "2023", 1, 0.10),
    _f("c_hot_metal", 4.40, "%C", "WSA", "2023", 1, 0.10),
    _f("c_carburiser", 80.0, "%C", "WSA", "2023", 1, 0.15, "calcined anthracite/petcoke fines"),
    _f("c_electrode", 99.0, "%C", "WSA", "2023", 1, 0.02, "graphite electrode"),
    _f("c_ferro_alloy", 2.00, "%C", "WSA", "2023", 1, 0.60, "blend; FeMn/SiMn ~1.5-7, FeSi ~0.1"),
    # carbon LEAVING the process (credits in the balance)
    _f("c_liquid_steel", 0.20, "%C", "WSA", "2023", 2, 0.30, "rebar grade; use mill test certificate"),
    _f("c_slag", 1.00, "%C", "ISO14404", "2013", 1, 0.50, "entrained carbon in slag"),
    _f("c_dust", 2.00, "%C", "ISO14404", "2013", 1, 0.60, "APC dust"),
]

# --------------------------------------------------------------------------
# Process (non-combustion) emission factors
# --------------------------------------------------------------------------
_PROCESS = [
    _f("ef_limestone", 0.4397, "tCO2/t", "IPCC", "2006", 1, 0.03, "CaCO3 calcination"),
    _f("ef_dolomite", 0.4763, "tCO2/t", "IPCC", "2006", 1, 0.03, "CaMg(CO3)2 calcination"),
    _f("ef_calcined_lime", 0.0, "tCO2/t", "IPCC", "2006", 1, 0.0, "already calcined; upstream only"),
]

# --------------------------------------------------------------------------
# Electricity
# --------------------------------------------------------------------------
_ELEC = [
    _f("grid_ef", 0.710, "tCO2/MWh", "CEA", "2024-25", 2, 0.05,
       "India grid average; state the CEA table and year used"),
    _f("grid_td_loss", 0.180, "fraction", "CEA", "2024-25", 2, 0.20,
       "T&D loss; upstream losses belong in Scope 3 Cat 3"),
    _f("ef_solar_onsite", 0.0, "tCO2/MWh", "GHGP", "2015", 1, 0.0,
       "zero only if the plant retains the attributes (no REC sale)"),
]

# --------------------------------------------------------------------------
# Scope 3 upstream (cradle-to-gate of purchased inputs), tCO2e/t unless noted
# --------------------------------------------------------------------------
_UPSTREAM = [
    _f("up_scrap", 0.0, "tCO2/t", "WSA", "2023", 1, 0.0,
       "cut-off / recycled-content approach; see methodology note"),
    _f("up_dri_coal", 1.21, "tCO2/t", "CCTS", "2024", 1, 0.35,
       "Indian coal DRI ranges 1.1-2.2; obtain supplier value"),
    _f("up_dri_gas", 0.78, "tCO2/t", "WSA", "2023", 1, 0.20),
    _f("up_pig_iron", 1.855, "tCO2/t", "WSA", "2023", 1, 0.20),
    _f("up_billet_generic", 2.068, "tCO2/t", "CCTS", "2024", 1, 0.45,
       "NATIONAL BLEND - dominated by BF-BOF. An IF-route billet is ~0.9-1.4. "
       "Use a supplier-specific factor wherever possible."),
    _f("up_billet_if_route", 1.15, "tCO2/t", "WSA", "2023", 2, 0.35,
       "indicative for scrap-fed induction furnace billet"),
    _f("up_ingot", 1.20, "tCO2/t", "WSA", "2023", 2, 0.40),
    _f("up_hr_coil", 2.30, "tCO2/t", "WSA", "2023", 1, 0.25),
    _f("up_wire_rod", 2.15, "tCO2/t", "WSA", "2023", 1, 0.25),
    _f("up_ferro_mn", 2.789, "tCO2/t", "WSA", "2023", 1, 0.25),
    _f("up_ferro_si", 4.000, "tCO2/t", "WSA", "2023", 1, 0.25),
    _f("up_silico_mn", 1.400, "tCO2/t", "WSA", "2023", 1, 0.25),
    _f("up_ferro_cr", 5.987, "tCO2/t", "WSA", "2023", 1, 0.25),
    _f("up_ferro_ni", 8.676, "tCO2/t", "WSA", "2023", 1, 0.30),
    _f("up_ferro_alloy_blend", 1.400, "tCO2/t", "WSA", "2023", 1, 0.60,
       "SiMn proxy; wrong by 4x for alloy-steel makers - specify the actual alloy"),
    _f("up_electrode", 0.650, "tCO2/t", "WSA", "2023", 1, 0.20),
    _f("up_carburiser", 0.480, "tCO2/t", "WSA", "2023", 1, 0.30),
    _f("up_lime", 0.950, "tCO2/t", "WSA", "2023", 1, 0.20),
    _f("up_dolomite_calcined", 1.100, "tCO2/t", "WSA", "2023", 1, 0.20),
    _f("up_limestone_raw", 0.020, "tCO2/t", "WSA", "2023", 1, 0.40, "quarrying only"),
    _f("up_refractory", 1.500, "tCO2/t", "WSA", "2023", 1, 0.40),
    _f("up_oxygen", 0.355, "tCO2/kNm3", "WSA", "2023", 1, 0.20),
    _f("up_nitrogen_argon", 0.103, "tCO2/kNm3", "WSA", "2023", 1, 0.20),
    _f("up_zinc", 2.500, "tCO2/t", "WSA", "2023", 1, 0.25, "galvanising"),
    # fuel upstream (extraction, refining, transport to gate)
    _f("up_diesel", 0.2465, "tCO2/kL", "WSA", "2023", 1, 0.20),
    _f("up_fo", 0.2760, "tCO2/kL", "WSA", "2023", 1, 0.20),
    _f("up_coal", 0.0800, "tCO2/t", "IPCC", "2019", 1, 0.40, "mining + transport, incl. CH4"),
    _f("up_png", 0.3000, "tCO2/tonne_fuel", "IPCC", "2019", 1, 0.30, "gas production and pipeline"),
    _f("up_lpg", 0.3000, "tCO2/t", "IPCC", "2019", 1, 0.30),
    _f("up_electrode_prod", 0.650, "tCO2/t", "WSA", "2023", 1, 0.20),
]

# --------------------------------------------------------------------------
# Transport (Scope 3 Cat 4/9) - tCO2 per tonne-km
# --------------------------------------------------------------------------
_TRANSPORT = [
    _f("tkm_road", 0.000082, "tCO2/t-km", "IPCC", "2019", 1, 0.25, "HDV truck"),
    _f("tkm_rail", 0.000018, "tCO2/t-km", "IPCC", "2019", 1, 0.25),
]

# --------------------------------------------------------------------------
# Global warming potentials
# --------------------------------------------------------------------------
GWP = {
    "AR5": {"CO2": 1.0, "CH4": 28.0, "N2O": 265.0},
    "AR6": {"CO2": 1.0, "CH4": 29.8, "N2O": 273.0},
}

_ALL = (_FUEL_CO2 + _BIOGENIC + _FUEL_CH4 + _FUEL_N2O + _NCV + _CARBON
        + _PROCESS + _ELEC + _UPSTREAM + _TRANSPORT)


class FactorSet:
    """Mutable, provenance-tracked factor registry."""

    LIBRARY_VERSION = "1.0.0"

    def __init__(self, gwp_set: str = "AR6"):
        if gwp_set not in GWP:
            raise ValueError(f"gwp_set must be one of {list(GWP)}")
        self.gwp_set = gwp_set
        self._f: Dict[str, Factor] = {f.key: f for f in _ALL}
        self._overrides: Dict[str, str] = {}

    # -- access -----------------------------------------------------------
    def __getitem__(self, key: str) -> float:
        try:
            return self._f[key].value
        except KeyError as e:
            raise KeyError(f"unknown factor '{key}'") from e

    def get(self, key: str, default: float | None = None) -> float:
        return self._f[key].value if key in self._f else default

    def meta(self, key: str) -> Factor:
        return self._f[key]

    def __contains__(self, key: str) -> bool:
        return key in self._f

    def __iter__(self) -> Iterator[Factor]:
        return iter(self._f.values())

    def gwp(self, gas: str) -> float:
        return GWP[self.gwp_set][gas]

    # -- modification -----------------------------------------------------
    def override(self, key: str, value: float, source: str, tier: int = 3,
                 uncertainty: float | None = None, note: str = "") -> None:
        """Replace a factor with a site-specific value; provenance is recorded."""
        if key not in self._f:
            raise KeyError(f"unknown factor '{key}'")
        old = self._f[key]
        self._f[key] = replace(
            old, value=float(value), source=source, tier=tier,
            uncertainty=old.uncertainty if uncertainty is None else uncertainty,
            note=note or f"overridden (was {old.value} from {old.source})",
        )
        self._overrides[key] = f"{old.value} -> {value} ({source}, tier {tier})"

    @property
    def overrides(self) -> Dict[str, str]:
        return dict(self._overrides)

    def tier_summary(self) -> Dict[int, int]:
        out: Dict[int, int] = {}
        for f in self._f.values():
            out[f.tier] = out.get(f.tier, 0) + 1
        return out

    def to_records(self) -> list[dict]:
        return [
            {"key": f.key, "value": f.value, "unit": f.unit, "source": f.source,
             "vintage": f.vintage, "tier": f.tier, "uncertainty": f.uncertainty, "note": f.note}
            for f in sorted(self._f.values(), key=lambda x: x.key)
        ]


DEFAULT_FACTORS = FactorSet()
