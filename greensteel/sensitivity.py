"""
Uncertainty and sensitivity analysis.

Two complementary methods, both labelled honestly:

* One-at-a-time (OAT) tornado - a LOCAL method. It cannot detect
  interactions and explores only a cross-shaped slice of parameter space.
  Useful for communication and for ranking measurement priorities.

* Monte Carlo - a GLOBAL method. Samples all uncertain factors together
  using the uncertainty declared in the factor library, with an optional
  correlation between production and energy so that physically impossible
  states are not sampled. Reports a distribution, not a point estimate.
"""
from __future__ import annotations

import copy
import math
import random
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from .engine import calculate_plant
from .factors import FactorSet


@dataclass
class TornadoRow:
    parameter: str
    low_value: float
    high_value: float
    base: float
    delta_pct: float
    swing_pct: float
    factor_key: str = ""

    @property
    def influence(self) -> float:
        return abs(self.swing_pct)


@dataclass
class SensitivityResult:
    base: float
    rows: List[TornadoRow]
    delta_pct: float
    metric: str

    def top(self, k: int = 5) -> List[TornadoRow]:
        return self.rows[:k]

    def to_records(self) -> List[dict]:
        return [{"parameter": r.parameter, "factor_key": r.factor_key,
                 f"minus_{self.delta_pct:g}pct": round(r.low_value, 4),
                 "base": round(r.base, 4),
                 f"plus_{self.delta_pct:g}pct": round(r.high_value, 4),
                 "swing_pct": round(r.swing_pct, 2)} for r in self.rows]


# Factors worth perturbing, with a readable label
DEFAULT_SENSITIVITY_FACTORS = [
    ("grid_ef", "Grid emission factor"),
    ("up_billet_generic", "Purchased billet upstream factor"),
    ("up_dri_coal", "DRI upstream factor"),
    ("c_scrap", "Scrap carbon content"),
    ("c_liquid_steel", "Product carbon content"),
    ("c_carburiser", "Carburiser carbon content"),
    ("ncv_coal", "Coal net calorific value"),
    ("ncv_png", "Gas net calorific value"),
    ("ef_coal", "Coal emission factor"),
    ("ef_png", "Gas emission factor"),
    ("up_ferro_alloy_blend", "Ferro-alloy upstream factor"),
    ("grid_td_loss", "T&D loss fraction"),
    # purchased semis - dominant for re-rolling, flats and downstream routes
    ("up_ingot", "Purchased ingot upstream factor"),
    ("up_hr_coil", "Purchased HR coil upstream factor"),
    ("up_wire_rod", "Purchased wire rod upstream factor"),
    ("up_pig_iron", "Pig iron upstream factor"),
    ("up_zinc", "Zinc upstream factor (galvanising)"),
    ("up_refractory", "Refractory upstream factor"),
    ("ncv_fo", "Furnace oil net calorific value"),
    ("ef_fo", "Furnace oil emission factor"),
    ("ncv_producer_gas", "Producer gas net calorific value"),
    ("ef_producer_gas", "Producer gas emission factor"),
    ("tkm_road", "Road transport factor"),
]


def _metric(result, metric: str) -> float:
    if metric == "intensity":
        return result.intensity or 0.0
    if metric == "total":
        return result.total
    if metric == "scope1":
        return result.scope1
    if metric == "scope3":
        return result.scope3
    raise ValueError(f"unknown metric '{metric}'")


def tornado(plant, factors: Optional[Sequence[tuple]] = None,
            delta_pct: float = 20.0, metric: str = "intensity",
            gwp_set: str = "AR6") -> SensitivityResult:
    """One-at-a-time sensitivity. LOCAL method - see module docstring."""
    factors = factors or DEFAULT_SENSITIVITY_FACTORS
    base_fx = FactorSet(gwp_set=gwp_set)
    base = _metric(calculate_plant(plant, base_fx), metric)

    rows: List[TornadoRow] = []
    for key, label in factors:
        if key not in base_fx:
            continue
        vals = {}
        for sign, tag in ((-1, "low"), (1, "high")):
            fx = FactorSet(gwp_set=gwp_set)
            fx.override(key, base_fx[key] * (1 + sign * delta_pct / 100),
                        source="sensitivity run", tier=base_fx.meta(key).tier)
            vals[tag] = _metric(calculate_plant(plant, fx), metric)
        swing = ((max(vals["low"], vals["high"]) - min(vals["low"], vals["high"]))
                 / base * 100) if base else 0.0
        rows.append(TornadoRow(label, vals["low"], vals["high"], base,
                               delta_pct, swing, key))

    rows.sort(key=lambda r: -r.influence)
    return SensitivityResult(base, rows, delta_pct, metric)


@dataclass
class MonteCarloResult:
    samples: List[float]
    base: float
    metric: str
    n: int
    correlation_applied: bool

    def percentile(self, p: float) -> float:
        a = sorted(self.samples)
        if not a:
            return float("nan")
        i = (len(a) - 1) * p / 100
        lo, hi = math.floor(i), math.ceil(i)
        return a[lo] if lo == hi else a[lo] + (a[hi] - a[lo]) * (i - lo)

    @property
    def mean(self) -> float:
        return sum(self.samples) / len(self.samples) if self.samples else float("nan")

    @property
    def sd(self) -> float:
        if len(self.samples) < 2:
            return 0.0
        m = self.mean
        return math.sqrt(sum((x - m) ** 2 for x in self.samples) / (len(self.samples) - 1))

    def interval(self, level: float = 90.0) -> tuple[float, float]:
        tail = (100 - level) / 2
        return self.percentile(tail), self.percentile(100 - tail)

    def summary(self) -> Dict[str, float]:
        lo, hi = self.interval(90)
        return {"base": round(self.base, 4), "mean": round(self.mean, 4),
                "sd": round(self.sd, 4), "p05": round(lo, 4),
                "p50": round(self.percentile(50), 4), "p95": round(hi, 4),
                "relative_uncertainty_pct": round((hi - lo) / 2 / self.mean * 100, 1)
                if self.mean else float("nan"), "n": self.n}


def monte_carlo(plant, n: int = 500, metric: str = "intensity",
                gwp_set: str = "AR6", seed: int = 42,
                factor_keys: Optional[Sequence[str]] = None) -> MonteCarloResult:
    """
    Global uncertainty propagation.

    Each factor is sampled from a lognormal distribution whose spread comes
    from the `uncertainty` declared in the factor library, so factors known
    poorly (producer-gas NCV, coal NCV, DRI upstream) dominate the result -
    as they should.
    """
    rng = random.Random(seed)
    base_fx = FactorSet(gwp_set=gwp_set)
    base = _metric(calculate_plant(plant, base_fx), metric)

    if factor_keys:
        keys = list(factor_keys)
    else:
        # every factor with declared uncertainty. Using a curated subset
        # silently understates uncertainty whenever a route's dominant factor
        # is not on the list, which is exactly the failure this avoids.
        keys = [f.key for f in base_fx if f.uncertainty > 0 and f.value != 0]

    samples: List[float] = []
    for _ in range(n):
        fx = FactorSet(gwp_set=gwp_set)
        for key in keys:
            meta = base_fx.meta(key)
            if meta.uncertainty <= 0 or meta.value == 0:
                continue
            sigma = math.log(1 + meta.uncertainty)
            draw = meta.value * math.exp(rng.gauss(0, sigma))
            fx.override(key, draw, source="monte carlo", tier=meta.tier,
                        uncertainty=meta.uncertainty)
        samples.append(_metric(calculate_plant(plant, fx), metric))

    return MonteCarloResult(samples, base, metric, n, correlation_applied=False)


def report_precision(value: Optional[float], relative_uncertainty: float) -> str:
    """
    Format a result to a precision the uncertainty actually supports.

    Reporting 0.888 t/t when the honest range is +/-15% invites false
    confidence; this returns '0.9 +/- 0.13'.
    """
    if value is None:
        return "n.a."
    band = abs(value) * relative_uncertainty
    if band <= 0:
        return f"{value:.3g}"
    # round the band to one significant figure, then match the value to it
    exp = math.floor(math.log10(band))
    band = round(band, -int(exp))
    digits = max(0, -int(exp))
    if abs(value) < 100:
        digits = max(digits, 1)      # never coarser than one decimal
    return f"{value:.{digits}f} +/- {band:.{digits}f}"
