"""
Input data model.

Design rules that follow directly from the review findings:

1. A missing value is None, never 0. `Quantity` distinguishes "not measured"
   from "measured as zero", and every downstream ratio returns None rather
   than a misleading number.
2. Every value carries a unit and a provenance flag (measured / calculated /
   estimated / default), because a verifier must know which is which.
3. Units are declared per value and converted on entry, so a plant recording
   gas in SCM is not silently treated as kilograms.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class Provenance(str, Enum):
    MEASURED = "measured"       # meter, weighbridge, invoice
    CALCULATED = "calculated"   # derived from other measured values
    ESTIMATED = "estimated"     # plant's engineering judgement
    DEFAULT = "default"         # library default, no site data
    MISSING = "missing"


# Unit conversion to the canonical unit for each dimension
_CONVERSIONS: Dict[str, Dict[str, float]] = {
    "mass_t": {"t": 1.0, "kg": 1e-3, "MT": 1.0, "tonne": 1.0, "quintal": 0.1},
    "volume_L": {"L": 1.0, "litre": 1.0, "kL": 1000.0, "m3": 1000.0},
    "energy_kWh": {"kWh": 1.0, "MWh": 1000.0, "units": 1.0, "kVAh": 1.0},
    "gas": {"kg": 1.0, "SCM": 0.803, "Nm3": 0.803, "MMBTU": 21.6, "t": 1000.0},
    "water_m3": {"m3": 1.0, "kL": 1.0, "L": 1e-3},
    "hours": {"h": 1.0, "hours": 1.0, "min": 1 / 60},
    "count": {"no": 1.0, "nos": 1.0, "heats": 1.0},
    "currency": {"INR": 1.0, "Rs": 1.0, "lakh": 1e5, "crore": 1e7, "AUD": None},
}

# Aliases treated as "not available"
_NA_TOKENS = {"", "na", "n.a.", "n/a", "nil", "-", "--", "none", "not available", "nm"}


def parse_value(raw) -> Optional[float]:
    """Convert a raw cell to float or None. Never returns 0 for a blank."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        f = float(raw)
        return None if f != f else f          # NaN -> None
    s = str(raw).strip().replace(",", "")
    if s.lower() in _NA_TOKENS:
        return None
    try:
        return float(s)
    except ValueError:
        return None


@dataclass
class Quantity:
    """A measured quantity with unit and provenance."""
    value: Optional[float]
    unit: str = "t"
    dimension: str = "mass_t"
    provenance: Provenance = Provenance.MEASURED
    note: str = ""

    @property
    def is_missing(self) -> bool:
        return self.value is None

    def canonical(self) -> Optional[float]:
        """Value converted to the canonical unit of its dimension."""
        if self.value is None:
            return None
        table = _CONVERSIONS.get(self.dimension, {})
        factor = table.get(self.unit)
        if factor is None:
            raise ValueError(
                f"unit '{self.unit}' not convertible in dimension '{self.dimension}'")
        return self.value * factor

    def or_zero(self) -> float:
        c = self.canonical()
        return 0.0 if c is None else c


def Q(value, unit="t", dimension="mass_t", provenance=Provenance.MEASURED) -> Quantity:
    v = parse_value(value)
    p = Provenance.MISSING if v is None else provenance
    return Quantity(v, unit, dimension, p)


@dataclass
class ModulePeriodData:
    """One process module, one reporting period."""
    module_code: str
    production: Quantity = field(default_factory=lambda: Q(None))
    input_charged: Quantity = field(default_factory=lambda: Q(None))
    materials: Dict[str, Quantity] = field(default_factory=dict)   # 'scrap' -> Quantity
    fuels: Dict[str, Quantity] = field(default_factory=dict)       # 'coal' -> Quantity
    electricity_kwh: Quantity = field(default_factory=lambda: Q(None, "kWh", "energy_kWh"))
    # melting-specific
    slag: Quantity = field(default_factory=lambda: Q(None))
    dust: Quantity = field(default_factory=lambda: Q(None))
    c_pct_product: Optional[float] = None       # from mill test certificate
    # rolling-specific
    scale: Quantity = field(default_factory=lambda: Q(None))
    # operations
    available_hours: Quantity = field(default_factory=lambda: Q(None, "h", "hours"))
    running_hours: Quantity = field(default_factory=lambda: Q(None, "h", "hours"))
    idle_hours: Quantity = field(default_factory=lambda: Q(None, "h", "hours"))
    heats: Quantity = field(default_factory=lambda: Q(None, "no", "count"))

    def material(self, name: str) -> float:
        q = self.materials.get(name)
        return q.or_zero() if q else 0.0

    def fuel(self, name: str) -> float:
        q = self.fuels.get(name)
        return q.or_zero() if q else 0.0

    def has_material(self, name: str) -> bool:
        q = self.materials.get(name)
        return bool(q and not q.is_missing)


@dataclass
class PeriodData:
    """One reporting period (typically one month) for the whole plant."""
    period: str
    modules: Dict[str, ModulePeriodData] = field(default_factory=dict)
    # site-level electricity
    grid_import_kwh: Quantity = field(default_factory=lambda: Q(None, "kWh", "energy_kWh"))
    grid_export_kwh: Quantity = field(default_factory=lambda: Q(None, "kWh", "energy_kWh"))
    solar_kwh: Quantity = field(default_factory=lambda: Q(None, "kWh", "energy_kWh"))
    dg_kwh: Quantity = field(default_factory=lambda: Q(None, "kWh", "energy_kWh"))
    other_kwh: Quantity = field(default_factory=lambda: Q(None, "kWh", "energy_kWh"))
    renewable_attributes_retained: bool = True   # False if RECs are sold
    # purchased semis and transport
    purchased: Dict[str, Quantity] = field(default_factory=dict)  # 'billet' -> Quantity
    transport_tkm: Dict[str, Quantity] = field(default_factory=dict)  # 'road' -> t-km
    # water and waste
    water_intake_m3: Quantity = field(default_factory=lambda: Q(None, "m3", "water_m3"))
    water_recycled_m3: Quantity = field(default_factory=lambda: Q(None, "m3", "water_m3"))
    water_effluent_m3: Quantity = field(default_factory=lambda: Q(None, "m3", "water_m3"))
    waste: Dict[str, Quantity] = field(default_factory=dict)
    # costs (native currency, canonical INR)
    costs: Dict[str, Quantity] = field(default_factory=dict)
    prices: Dict[str, float] = field(default_factory=dict)

    def module(self, code: str) -> Optional[ModulePeriodData]:
        return self.modules.get(code)

    def modules_of_kind(self, kind: str, route) -> List[ModulePeriodData]:
        from .routes import MODULES
        return [m for c, m in self.modules.items()
                if c in MODULES and MODULES[c].kind == kind]


@dataclass
class PlantConfig:
    name: str
    route_code: str
    cluster: str = ""
    state: str = ""
    financial_year: str = ""
    extra_modules: List[str] = field(default_factory=list)
    # methodology choices that must be declared
    scrap_approach: str = "cut_off"        # cut_off | avoided_burden
    consolidation: str = "operational_control"
    job_work_rule: str = "processor_carries_scope12"
    gwp_set: str = "AR6"
    include_ch4_n2o: bool = True
    include_transport: bool = True
    notes: str = ""


@dataclass
class PlantData:
    config: PlantConfig
    periods: List[PeriodData] = field(default_factory=list)

    @property
    def n_periods(self) -> int:
        return len(self.periods)
