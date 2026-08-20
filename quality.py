"""
Data quality and statistics.

Two principles from the expert critique:

1. Missing data must never look like good performance. Every check
   distinguishes "not recorded" from "recorded as zero".
2. Statistics must not over-claim. With twelve monthly observations,
   quartile-based methods are unreliable, so the module reports the
   sample size with every result and refuses to emit inferential
   statistics below a minimum n.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Sequence

from .routes import MODULES, Route

MIN_N_ROBUST = 8       # below this, outlier screening is advisory only
MIN_N_QUARTILE = 12    # below this, do not report quartiles as distributional


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


@dataclass
class Issue:
    severity: Severity
    period: str
    module: str
    message: str
    fix: str = ""


@dataclass
class QualityReport:
    issues: List[Issue] = field(default_factory=list)
    completeness_pct: float = 0.0
    fields_expected: int = 0
    fields_present: int = 0
    tier_summary: Dict[int, int] = field(default_factory=dict)

    def by_severity(self, sev: Severity) -> List[Issue]:
        return [i for i in self.issues if i.severity == sev]

    @property
    def blocking(self) -> List[Issue]:
        return [i for i in self.issues
                if i.severity in (Severity.CRITICAL, Severity.HIGH)]

    def to_records(self) -> List[dict]:
        return [{"severity": i.severity.value, "period": i.period, "module": i.module,
                 "issue": i.message, "suggested_fix": i.fix} for i in self.issues]


# --------------------------------------------------------------------------
# descriptive statistics
# --------------------------------------------------------------------------
@dataclass
class Stats:
    n: int
    mean: float
    median: float
    sd: float
    cv: float
    minimum: float
    maximum: float
    q1: Optional[float] = None
    q3: Optional[float] = None
    iqr: Optional[float] = None
    lo_fence: Optional[float] = None
    hi_fence: Optional[float] = None
    mad: Optional[float] = None
    quartiles_reliable: bool = False
    note: str = ""

    def is_outlier(self, v: float) -> bool:
        """Robust screening; MAD-based when n is small."""
        if self.mad is not None and self.mad > 0:
            return abs(v - self.median) / (1.4826 * self.mad) > 3.5
        if self.lo_fence is not None and self.hi_fence is not None:
            return v < self.lo_fence or v > self.hi_fence
        return False


def describe(values: Sequence[Optional[float]]) -> Optional[Stats]:
    a = sorted(v for v in values if v is not None and math.isfinite(v))
    n = len(a)
    if n == 0:
        return None
    mean = sum(a) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in a) / (n - 1)) if n > 1 else 0.0

    def q(p: float) -> float:
        i = (n - 1) * p
        lo, hi = math.floor(i), math.ceil(i)
        return a[lo] if lo == hi else a[lo] + (a[hi] - a[lo]) * (i - lo)

    median = q(0.5)
    mad = sorted(abs(x - median) for x in a)[n // 2] if n >= 3 else None
    st = Stats(n=n, mean=mean, median=median, sd=sd,
               cv=(sd / mean if mean else 0.0), minimum=a[0], maximum=a[-1], mad=mad)
    if n >= MIN_N_QUARTILE:
        st.q1, st.q3 = q(0.25), q(0.75)
        st.iqr = st.q3 - st.q1
        st.lo_fence = st.q1 - 1.5 * st.iqr
        st.hi_fence = st.q3 + 1.5 * st.iqr
        st.quartiles_reliable = True
    else:
        st.note = (f"n={n}: quartiles not reported. Distributional statistics "
                   f"require at least {MIN_N_QUARTILE} observations; outlier "
                   f"screening below that is advisory only.")
    return st


def find_outliers(values: Sequence[Optional[float]],
                  labels: Sequence[str]) -> List[tuple[str, float]]:
    st = describe(values)
    if st is None or st.n < MIN_N_ROBUST:
        return []
    return [(lab, v) for lab, v in zip(labels, values)
            if v is not None and st.is_outlier(v)]


# --------------------------------------------------------------------------
# validation
# --------------------------------------------------------------------------
def _add(rep, sev, period, module, msg, fix=""):
    rep.issues.append(Issue(sev, period, module, msg, fix))


def validate(plant, result, route: Route) -> QualityReport:
    """Run every plausibility, balance and dependency check."""
    rep = QualityReport()
    expected = present = 0

    for pd_, pr in zip(plant.periods, result.periods):
        per = pd_.period

        # --- carbon balance closure --------------------------------------
        cb = pr.carbon_balance
        if cb and not cb.closed:
            _add(rep, Severity.CRITICAL, per, "melting", cb.warning,
                 "Record carburiser consumption and confirm product carbon % "
                 "from the mill test certificate.")

        for code, mod in pd_.modules.items():
            kind = MODULES[code].kind if code in MODULES else ""
            prod = mod.production.canonical()
            charged = mod.input_charged.canonical()
            elec = mod.electricity_kwh.canonical()

            expected += 3
            present += sum(x is not None for x in (prod, charged, elec))

            # negative values
            for name, q in list(mod.materials.items()) + list(mod.fuels.items()):
                v = q.canonical()
                if v is not None and v < 0:
                    _add(rep, Severity.HIGH, per, code,
                         f"Negative value for {name} ({v:g})",
                         "Check the entry; quantities cannot be negative.")

            # production without energy
            if prod and kind in ("MELTING", "REFINING", "ROLLING") and not elec:
                _add(rep, Severity.HIGH, per, code,
                     f"{prod:g} t produced but no electricity recorded",
                     "Scope 2 is understated. Enter the module's kWh or its "
                     "share of the plant meter, flagged as estimated.")

            # rolling without reheating fuel (indirect routes only)
            if kind == "ROLLING" and prod and route.rolling_mode == "indirect":
                rh = [m for c, m in pd_.modules.items()
                      if c in MODULES and MODULES[c].kind == "REHEATING"]
                if rh and not any(q.canonical() for m in rh for q in m.fuels.values()):
                    _add(rep, Severity.HIGH, per, code,
                         "Rolling recorded with no reheating-furnace fuel",
                         "Scope 1 badly understated on an indirect-rolling route.")

            # yields above 100 %
            if prod and charged and prod > charged * 1.001:
                _add(rep, Severity.HIGH, per, code,
                     f"Output {prod:g} t exceeds input {charged:g} t "
                     f"(yield {prod / charged * 100:.1f}%)",
                     "Input understated or output overstated; check weighbridge "
                     "records and internal transfers.")

            # melting-specific
            if kind == "MELTING":
                if prod and not mod.has_material("carburiser"):
                    _add(rep, Severity.HIGH, per, code,
                         "No carburiser recorded for a melting module",
                         "Scrap-fed induction and arc furnaces normally add "
                         "5-15 kg/t of carburiser. If genuinely none, enter 0.")
                if prod and mod.slag.is_missing:
                    _add(rep, Severity.MEDIUM, per, code,
                         "Slag not recorded",
                         "Slag carbon is a credit in the mass balance and slag "
                         "is a waste-footprint input.")
                if mod.c_pct_product is None:
                    _add(rep, Severity.MEDIUM, per, code,
                         "Product carbon % not supplied; grade default used",
                         "Enter the carbon from the mill test certificate; the "
                         "carbon balance is sensitive to it.")
                ls = prod
                slag = mod.slag.canonical()
                if ls and slag:
                    kg_t = slag / ls * 1000
                    if kg_t > 40:
                        _add(rep, Severity.MEDIUM, per, code,
                             f"Slag rate {kg_t:.0f} kg/t is high for this route "
                             f"(induction melting is typically 15-30 kg/t)",
                             "Confirm the slag tonnage and whether it includes "
                             "refractory or skull.")

            # reheating idle burn
            if kind == "REHEATING" and mod.idle_hours.is_missing and prod:
                _add(rep, Severity.LOW, per, code,
                     "Idle hours not recorded",
                     "Specific fuel consumption cannot be corrected for idling "
                     "without it, so low-utilisation months look inefficient.")

            # rolling scale
            if kind == "ROLLING" and prod and mod.scale.is_missing:
                _add(rep, Severity.LOW, per, code, "Mill scale not recorded",
                     "Scale-by-difference is computed instead; pit collection "
                     "under-reports because some scale leaves with the water.")

        # --- site level ---------------------------------------------------
        expected += 4
        present += sum(x.canonical() is not None for x in
                       (pd_.grid_import_kwh, pd_.solar_kwh, pd_.water_intake_m3,
                        pd_.dg_kwh))

        if (pd_.dg_kwh.canonical() or 0) > 0:
            dg_fuel = any(m.fuel("diesel") or m.fuel("fo")
                          for m in pd_.modules.values())
            if not dg_fuel:
                _add(rep, Severity.HIGH, per, "DG",
                     "DG generation recorded with no diesel consumption",
                     "DG emissions would read zero. Enter DG diesel litres.")

        if pd_.water_intake_m3.is_missing and pr.kpis.get("final_product_t"):
            _add(rep, Severity.MEDIUM, per, "site", "No water intake recorded",
                 "Water intensity cannot be reported for this period.")

        if not pd_.renewable_attributes_retained and (pd_.solar_kwh.canonical() or 0):
            _add(rep, Severity.INFO, per, "site",
                 "RECs sold: market-based Scope 2 excludes the solar benefit",
                 "This is correct GHG Protocol treatment, shown for awareness.")

    # --- dominant generic factor ---------------------------------------
    contrib = result.contribution()
    total = sum(contrib.values()) or 1
    for src, val in contrib.items():
        share = val / total
        if share < 0.25:
            continue
        low = src.lower()
        if "billet" in low or "ingot" in low or "slab" in low:
            _add(rep, Severity.HIGH, "all", "scope 3",
                 f"{src} is {share*100:.0f}% of the footprint but uses the generic "
                 f"national billet factor (2.068 tCO2/t), which is dominated by "
                 f"blast-furnace production. An induction-furnace billet is nearer "
                 f"0.9-1.4.",
                 "Obtain a supplier-specific factor, or apply 'up_billet_if_route' "
                 "if the supplier is known to be a scrap-fed induction unit. Until "
                 "then treat this result as provisional.")
        elif "dri" in low:
            _add(rep, Severity.MEDIUM, "all", "scope 3",
                 f"{src} is {share*100:.0f}% of the footprint and uses a default "
                 f"DRI factor with +/-35% declared uncertainty.",
                 "Coal-based DRI ranges 1.1-2.2 tCO2/t depending on coal quality "
                 "and kiln. Ask the supplier for their figure.")

    # --- statistical outliers ------------------------------------------
    labels = [p.period for p in result.periods]
    for kpi, label in [("ghg_intensity", "GHG intensity"),
                       ("melting_sec_kwh_t", "Melting specific power"),
                       ("water_intensity_m3_t", "Water intensity"),
                       ("rolling_yield_pct", "Rolling yield")]:
        series = result.kpi_series(kpi)
        for per, val in find_outliers(series, labels):
            st = describe(series)
            _add(rep, Severity.MEDIUM, per, "statistics",
                 f"{label} = {val:.3g} is a statistical outlier "
                 f"(median {st.median:.3g}, n={st.n})",
                 "Investigate whether this is a real operational event or a "
                 "recording error. Screening only, not a determination.")

    rep.fields_expected = expected
    rep.fields_present = present
    rep.completeness_pct = round(100 * present / expected, 1) if expected else 0.0
    return rep


def normalise_sec(sec_values: Sequence[Optional[float]],
                  dri_share_pct: Sequence[Optional[float]],
                  reference_dri_pct: float = 0.0) -> List[Optional[float]]:
    """
    Correct melting specific energy for charge mix.

    Adding DRI raises specific power because its gangue must be melted and
    slagged. Comparing raw kWh/t across months with different charge mixes
    confounds charge composition with furnace performance. A simple linear
    correction of ~3.5 kWh/t per percentage point of DRI is applied; plants
    with enough data should regress their own coefficient.
    """
    COEF = 3.5
    out = []
    for sec, dri in zip(sec_values, dri_share_pct):
        if sec is None:
            out.append(None)
        else:
            d = dri or 0.0
            out.append(sec - COEF * (d - reference_dri_pct))
    return out
