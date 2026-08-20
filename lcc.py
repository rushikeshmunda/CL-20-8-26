"""
Life cycle costing and techno-economic assessment.

Corrections applied from the expert critique:

* Capital cost is an explicit input, never hard-coded.
* Real and nominal are kept separate. Cash flows are stated in real terms
  and discounted at a real rate; a nominal rate is converted via Fisher.
* Replacement and residual values are modelled.
* Tax and depreciation are included, including accelerated depreciation
  on renewable assets, which materially changes solar economics in India.
* NPV, IRR and levelised cost lead; simple payback is retained only as a
  familiar secondary indicator, with its limitations stated.
* Currency conversion happens at presentation, never inside the maths,
  and both market and PPP rates are supported.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

# ---------------------------------------------------------------- currency
@dataclass(frozen=True)
class Currency:
    code: str
    symbol: str
    rate_from_inr: float          # 1 INR = rate units of this currency
    basis: str = "market"         # market | ppp
    as_of: str = ""

    def convert(self, inr_amount: float) -> float:
        return inr_amount * self.rate_from_inr

    def fmt(self, inr_amount: float, decimals: int = 0) -> str:
        return f"{self.symbol}{self.convert(inr_amount):,.{decimals}f}"


INR = Currency("INR", "₹", 1.0, "market", "base")
AUD_MARKET = Currency("AUD", "A$", 0.0185, "market", "update before publishing")
AUD_PPP = Currency("AUD", "A$", 0.0430, "ppp", "OECD PPP order of magnitude")


def fisher_real_rate(nominal: float, inflation: float) -> float:
    """Convert a nominal discount rate to a real one."""
    return (1 + nominal) / (1 + inflation) - 1


def crf(rate: float, years: int) -> float:
    """Capital recovery factor."""
    if rate == 0:
        return 1.0 / years
    return rate * (1 + rate) ** years / ((1 + rate) ** years - 1)


def annuity_factor(rate: float, years: int) -> float:
    if rate == 0:
        return float(years)
    return (1 - (1 + rate) ** -years) / rate


# ---------------------------------------------------------------- LCC model
@dataclass
class CapitalItem:
    name: str
    cost_inr: float
    life_years: int
    replacement_years: Sequence[int] = ()   # years in which it is replaced
    residual_fraction: float = 0.0
    depreciation_rate: float = 0.15         # written-down value rate
    accelerated: bool = False               # e.g. renewable assets


@dataclass
class OperatingItem:
    name: str
    annual_inr: float
    escalation: float = 0.0                 # real escalation above inflation
    category: str = "opex"


@dataclass
class EconomicAssumptions:
    nominal_discount_rate: float = 0.13
    inflation: float = 0.05
    horizon_years: int = 20
    tax_rate: float = 0.25
    carbon_price_inr_per_t: float = 0.0
    carbon_price_escalation: float = 0.0

    @property
    def real_discount_rate(self) -> float:
        return fisher_real_rate(self.nominal_discount_rate, self.inflation)


@dataclass
class LCCResult:
    annualised_inr: float
    npv_inr: float
    per_tonne_inr: Optional[float]
    contribution: Dict[str, float]
    assumptions: EconomicAssumptions
    carbon_cost_share: Optional[float]

    def in_currency(self, cur: Currency) -> Dict[str, float]:
        return {"annualised": cur.convert(self.annualised_inr),
                "npv": cur.convert(self.npv_inr),
                "per_tonne": cur.convert(self.per_tonne_inr) if self.per_tonne_inr else None}


def life_cycle_cost(capital: Sequence[CapitalItem],
                    operating: Sequence[OperatingItem],
                    annual_production_t: Optional[float],
                    annual_emissions_t: float,
                    asm: EconomicAssumptions) -> LCCResult:
    r = asm.real_discount_rate
    yrs = asm.horizon_years
    af = annuity_factor(r, yrs)
    contribution: Dict[str, float] = {}

    # capital: initial outlay plus discounted replacements minus residual
    for c in capital:
        pv = c.cost_inr
        for yr in c.replacement_years:
            if yr < yrs:
                pv += c.cost_inr / (1 + r) ** yr
        if c.residual_fraction:
            pv -= c.cost_inr * c.residual_fraction / (1 + r) ** yrs
        # tax shield from depreciation (written-down value, simplified)
        if asm.tax_rate:
            rate = 0.40 if c.accelerated else c.depreciation_rate
            shield, wdv = 0.0, c.cost_inr
            for y in range(1, min(yrs, 15) + 1):
                dep = wdv * rate
                shield += dep * asm.tax_rate / (1 + r) ** y
                wdv -= dep
            pv -= shield
        contribution[c.name] = pv / af          # annualised
    # operating
    for o in operating:
        pv = sum(o.annual_inr * (1 + o.escalation) ** y / (1 + r) ** y
                 for y in range(1, yrs + 1))
        contribution[o.name] = pv / af

    # carbon
    carbon_annual = None
    if asm.carbon_price_inr_per_t:
        pv = sum(annual_emissions_t * asm.carbon_price_inr_per_t
                 * (1 + asm.carbon_price_escalation) ** y / (1 + r) ** y
                 for y in range(1, yrs + 1))
        carbon_annual = pv / af
        contribution["Carbon cost"] = carbon_annual

    annualised = sum(contribution.values())
    return LCCResult(
        annualised_inr=annualised,
        npv_inr=annualised * af,
        per_tonne_inr=(annualised / annual_production_t) if annual_production_t else None,
        contribution=dict(sorted(contribution.items(), key=lambda kv: -kv[1])),
        assumptions=asm,
        carbon_cost_share=(carbon_annual / annualised) if carbon_annual and annualised else None,
    )


# ---------------------------------------------------------------- interventions
@dataclass
class Intervention:
    name: str
    capex_inr: float
    annual_saving_inr: float
    co2_saved_t: float
    energy_saved_gj: float = 0.0
    water_saved_m3: float = 0.0
    life_years: int = 15
    feasibility: int = 3                  # 1-5
    opex_delta_inr: float = 0.0
    overlaps_with: Sequence[str] = ()     # names whose savings overlap
    note: str = ""

    def npv(self, asm: EconomicAssumptions) -> float:
        r = asm.real_discount_rate
        af = annuity_factor(r, min(self.life_years, asm.horizon_years))
        net = self.annual_saving_inr - self.opex_delta_inr
        if asm.carbon_price_inr_per_t:
            net += self.co2_saved_t * asm.carbon_price_inr_per_t
        return net * af - self.capex_inr

    def irr(self, asm: EconomicAssumptions, lo=-0.9, hi=3.0) -> Optional[float]:
        net = self.annual_saving_inr - self.opex_delta_inr
        if asm.carbon_price_inr_per_t:
            net += self.co2_saved_t * asm.carbon_price_inr_per_t
        if self.capex_inr <= 0 or net <= 0:
            return None
        n = min(self.life_years, asm.horizon_years)
        f = lambda r: net * annuity_factor(r, n) - self.capex_inr
        if f(lo) * f(hi) > 0:
            return None
        for _ in range(200):
            mid = (lo + hi) / 2
            if f(lo) * f(mid) <= 0:
                hi = mid
            else:
                lo = mid
        return (lo + hi) / 2

    def simple_payback(self) -> Optional[float]:
        net = self.annual_saving_inr - self.opex_delta_inr
        if self.capex_inr <= 0 or net <= 0:
            return None
        return self.capex_inr / net

    def abatement_cost(self, asm: EconomicAssumptions) -> Optional[float]:
        """Levelised cost per tonne CO2; negative means it pays for itself."""
        if self.co2_saved_t <= 0:
            return None
        r = asm.real_discount_rate
        n = min(self.life_years, asm.horizon_years)
        annualised_capex = self.capex_inr * crf(r, n)
        net_cost = annualised_capex - (self.annual_saving_inr - self.opex_delta_inr)
        return net_cost / self.co2_saved_t


def macc(interventions: Sequence[Intervention], asm: EconomicAssumptions,
         adjust_overlap: bool = True) -> List[dict]:
    """
    Marginal abatement cost curve, sorted cheapest first.

    Overlap adjustment: measures that act on the same energy flow (for
    example efficiency and renewable supply both claiming the same kWh)
    would otherwise double count. Later measures in an overlap group have
    their abatement discounted by the fraction already captured.
    """
    ordered = sorted(interventions, key=lambda i: i.abatement_cost(asm) or 0)
    claimed: Dict[str, float] = {}
    rows = []
    for iv in ordered:
        co2 = iv.co2_saved_t
        if adjust_overlap and iv.overlaps_with:
            reduction = sum(claimed.get(o, 0.0) for o in iv.overlaps_with)
            co2 = max(co2 * (1 - min(reduction, 0.9)), 0.0)
        claimed[iv.name] = 0.35 if iv.overlaps_with else 0.25
        rows.append({
            "name": iv.name,
            "abatement_cost_inr_per_t": iv.abatement_cost(asm),
            "co2_saved_t": co2,
            "co2_saved_unadjusted_t": iv.co2_saved_t,
            "capex_inr": iv.capex_inr,
            "npv_inr": iv.npv(asm),
            "irr": iv.irr(asm),
            "simple_payback_yr": iv.simple_payback(),
        })
    return rows


# ---------------------------------------------------------------- renewables
@dataclass
class SolarAssumptions:
    capex_inr_per_kw: float = 35000
    cuf: float = 0.19
    om_pct: float = 0.01
    degradation: float = 0.006
    inverter_replacement_year: int = 12
    inverter_cost_fraction: float = 0.12
    life_years: int = 25
    accelerated_depreciation: bool = True
    day_load_fraction: float = 0.40      # share of load coincident with generation
    banking_allowed: bool = True
    banking_loss: float = 0.02


def solar_sweep(annual_kwh: float, tariff_inr_per_kwh: float,
                grid_ef: float, asm: EconomicAssumptions,
                sa: SolarAssumptions, annual_production_t: Optional[float] = None,
                steps: int = 11) -> List[dict]:
    """
    Renewable share sweep with a physically grounded utilisation limit.

    Above the share the site can absorb during daylight, further generation
    is either banked (with a loss) or curtailed. This replaces the arbitrary
    linear derate used in the earlier prototype.
    """
    out = []
    r = asm.real_discount_rate
    for i in range(steps):
        share = i / (steps - 1)
        target_kwh = annual_kwh * share
        kw = target_kwh / (sa.cuf * 8760) if sa.cuf else 0.0
        capex = kw * sa.capex_inr_per_kw

        # how much is actually useful
        direct_limit = annual_kwh * sa.day_load_fraction
        direct = min(target_kwh, direct_limit)
        surplus = max(target_kwh - direct_limit, 0.0)
        usable = direct + (surplus * (1 - sa.banking_loss) if sa.banking_allowed else 0.0)
        utilisation = usable / target_kwh if target_kwh else 1.0

        # lifetime energy with degradation, levelised
        pv_energy = sum(usable * (1 - sa.degradation) ** y / (1 + r) ** y
                        for y in range(1, sa.life_years + 1))
        pv_cost = capex + sum(capex * sa.om_pct / (1 + r) ** y
                              for y in range(1, sa.life_years + 1))
        if sa.inverter_replacement_year < sa.life_years:
            pv_cost += (capex * sa.inverter_cost_fraction
                        / (1 + r) ** sa.inverter_replacement_year)
        if asm.tax_rate:
            rate = 0.40 if sa.accelerated_depreciation else 0.15
            shield, wdv = 0.0, capex
            for y in range(1, 11):
                dep = wdv * rate
                shield += dep * asm.tax_rate / (1 + r) ** y
                wdv -= dep
            pv_cost -= shield
        lcoe = pv_cost / pv_energy if pv_energy else None

        saving = usable * (tariff_inr_per_kwh - (lcoe or 0))
        co2 = usable / 1000 * grid_ef
        if asm.carbon_price_inr_per_t:
            saving += co2 * asm.carbon_price_inr_per_t
        payback = capex / saving if saving > 0 else None
        npv = saving * annuity_factor(r, sa.life_years) - capex

        out.append({
            "re_share_pct": round(share * 100),
            "capacity_kw": round(kw),
            "investment_inr": round(capex),
            "investment_per_annual_t": round(capex / annual_production_t)
            if annual_production_t else None,
            "usable_kwh": round(usable),
            "utilisation_pct": round(utilisation * 100, 1),
            "lcoe_inr_per_kwh": round(lcoe, 2) if lcoe else None,
            "annual_saving_inr": round(saving),
            "co2_abated_t": round(co2, 1),
            "simple_payback_yr": round(payback, 2) if payback else None,
            "npv_inr": round(npv),
            "note": "within daylight load" if surplus == 0 else
                    ("banked surplus" if sa.banking_allowed else "surplus curtailed"),
        })
    return out
