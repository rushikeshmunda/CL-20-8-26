"""
Process modules and production routes.

A ROUTE is an ordered composition of MODULES. The route a plant selects
determines which input fields it is asked for, so a PNG-fired re-roller
never sees coal-gasifier or melting fields.

Module kinds
------------
MELTING     induction furnace, electric arc furnace
REFINING    ladle refining furnace, AOD, VD, ESR  (secondary steelmaking)
CASTING     continuous casting (billet/bloom/slab), ingot / pit casting
REHEATING   pusher, walking beam, soaking pit, induction billet heater
ROLLING     bar/rod, TMT, wire rod, section, strip, plate, cold rolling
FINISHING   TMT quenching, cooling bed, cutting, heat treatment
DOWNSTREAM  wire drawing, galvanising, pipe/tube, bright bar
UTILITY     oxygen plant, producer-gas plant, DG set, captive power, boiler
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Sequence

# --------------------------------------------------------------------------
# Energy carriers a module may use
# --------------------------------------------------------------------------
ENERGY_CARRIERS = [
    "electricity", "coal", "coke", "petcoke", "producer_gas", "png", "lng",
    "lpg", "fo", "lshs", "diesel", "biomass", "biochar",
]

# Materials that can enter a module
MATERIAL_INPUTS = [
    "scrap", "return_scrap", "dri", "hbi", "pig_iron", "hot_metal", "ferro_alloy",
    "carburiser", "electrode", "limestone", "dolomite", "calcined_lime",
    "billet", "bloom", "ingot", "slab", "hr_coil", "wire_rod", "refractory",
    "oxygen", "nitrogen_argon", "zinc",
]


@dataclass(frozen=True)
class Module:
    code: str
    kind: str
    label: str
    materials: Sequence[str] = ()
    carriers: Sequence[str] = ()
    output: str = ""
    note: str = ""


MODULES: Dict[str, Module] = {m.code: m for m in [
    # ---- melting -------------------------------------------------------
    Module("IF", "MELTING", "Induction furnace",
           ("scrap", "return_scrap", "dri", "hbi", "pig_iron", "ferro_alloy",
            "carburiser", "limestone", "dolomite", "refractory"),
           ("electricity",), "liquid_steel",
           "No refining; carbon adjusted with carburiser. Slag 15-30 kg/t."),
    Module("EAF", "MELTING", "Electric arc furnace",
           ("scrap", "return_scrap", "dri", "hbi", "pig_iron", "hot_metal", "ferro_alloy",
            "carburiser", "electrode", "limestone", "dolomite", "calcined_lime",
            "oxygen", "refractory"),
           ("electricity", "png", "lng", "fo", "diesel", "coal"), "liquid_steel",
           "Oxy-fuel burners and injection carbon are common; electrodes consumed."),
    # ---- secondary steelmaking / refining -------------------------------
    Module("LRF", "REFINING", "Ladle refining furnace",
           ("ferro_alloy", "electrode", "calcined_lime", "carburiser",
            "nitrogen_argon", "refractory"),
           ("electricity",), "refined_steel"),
    Module("AOD", "REFINING", "Argon oxygen decarburisation",
           ("ferro_alloy", "oxygen", "nitrogen_argon", "calcined_lime", "refractory"),
           ("electricity",), "refined_steel", "Stainless / alloy steel."),
    Module("VD", "REFINING", "Vacuum degassing",
           ("nitrogen_argon", "refractory"), ("electricity", "png"), "refined_steel"),
    Module("ESR", "REFINING", "Electro-slag remelting",
           ("electrode", "refractory"), ("electricity",), "remelted_ingot",
           "Specialty steel; very high specific power."),
    # ---- casting --------------------------------------------------------
    Module("CCM_BILLET", "CASTING", "Continuous casting - billet",
           ("nitrogen_argon", "refractory"), ("electricity", "png", "lpg", "fo"), "billet"),
    Module("CCM_BLOOM", "CASTING", "Continuous casting - bloom",
           ("nitrogen_argon", "refractory"), ("electricity", "png", "lpg", "fo"), "bloom"),
    Module("CCM_SLAB", "CASTING", "Continuous casting - slab",
           ("nitrogen_argon", "refractory"), ("electricity", "png", "lpg", "fo"), "slab"),
    Module("INGOT", "CASTING", "Ingot / pit casting",
           ("refractory",), ("electricity", "png", "lpg", "fo"), "ingot",
           "Common in older cluster units; yield typically 88-93%."),
    # ---- reheating ------------------------------------------------------
    Module("RHF_PUSHER", "REHEATING", "Reheating furnace - pusher type", (),
           ("coal", "producer_gas", "png", "lpg", "fo", "lshs", "diesel", "biomass"),
           "hot_stock", "Idle burn during delays must be separated."),
    Module("RHF_WALKING", "REHEATING", "Reheating furnace - walking beam", (),
           ("coal", "producer_gas", "png", "lng", "fo", "lshs", "biomass"), "hot_stock"),
    Module("SOAKING_PIT", "REHEATING", "Soaking pit (ingot route)", (),
           ("coal", "producer_gas", "png", "fo", "lshs"), "hot_stock"),
    Module("IND_HEATER", "REHEATING", "Induction billet heater", (),
           ("electricity",), "hot_stock", "Electric alternative to a fuel-fired furnace."),
    # ---- rolling --------------------------------------------------------
    Module("MILL_TMT", "ROLLING", "TMT / rebar mill", (), ("electricity",), "tmt_bar"),
    Module("MILL_BAR", "ROLLING", "Bar and rod mill", (), ("electricity",), "bar_rod"),
    Module("MILL_WIRE", "ROLLING", "Wire rod mill", (), ("electricity",), "wire_rod"),
    Module("MILL_SECTION", "ROLLING", "Structural / section mill", (), ("electricity",), "section"),
    Module("MILL_STRIP", "ROLLING", "Strip / narrow HSM", (), ("electricity",), "hr_strip"),
    Module("MILL_PLATE", "ROLLING", "Plate mill", (), ("electricity",), "plate"),
    Module("CRM", "ROLLING", "Cold rolling mill", ("hr_coil",),
           ("electricity", "png", "lpg"), "cr_coil"),
    # ---- finishing ------------------------------------------------------
    Module("QUENCH", "FINISHING", "TMT quenching (thermex type)", (), ("electricity",), "tmt_bar",
           "Dedicated high-pressure water circuit; largest single water user."),
    Module("HEAT_TREAT", "FINISHING", "Heat treatment / annealing", (),
           ("electricity", "png", "lpg", "fo"), "treated_product"),
    # ---- downstream -----------------------------------------------------
    Module("WIRE_DRAW", "DOWNSTREAM", "Wire drawing", ("wire_rod",), ("electricity",), "wire"),
    Module("GALV", "DOWNSTREAM", "Galvanising / coating", ("zinc",),
           ("electricity", "png", "lpg", "fo"), "galvanised_product"),
    Module("PIPE", "DOWNSTREAM", "Pipe and tube mill", ("hr_coil",),
           ("electricity", "png"), "pipe"),
    Module("BRIGHT_BAR", "DOWNSTREAM", "Bright bar (drawn / peeled)", ("bar_rod",),
           ("electricity",), "bright_bar"),
    # ---- utilities ------------------------------------------------------
    Module("DG", "UTILITY", "Diesel generator set", (), ("diesel", "fo", "lshs"), "electricity"),
    Module("CPP", "UTILITY", "Captive power plant", (), ("coal", "biomass", "png"), "electricity"),
    Module("SOLAR", "UTILITY", "Solar / renewable generation", (), (), "electricity"),
    Module("PG_PLANT", "UTILITY", "Producer gas plant", (), ("coal",), "producer_gas"),
    Module("O2_PLANT", "UTILITY", "Oxygen plant", (), ("electricity",), "oxygen"),
    Module("BOILER", "UTILITY", "Boiler (process steam)", (),
           ("coal", "biomass", "png", "fo"), "steam"),
]}


@dataclass(frozen=True)
class Route:
    code: str
    label: str
    modules: Sequence[str]
    feedstock: Sequence[str]
    products: Sequence[str]
    rolling_mode: str = "n/a"       # direct | indirect | n/a
    note: str = ""

    @property
    def module_objs(self) -> List[Module]:
        return [MODULES[m] for m in self.modules]

    def kinds(self) -> List[str]:
        return [MODULES[m].kind for m in self.modules]

    def has_kind(self, kind: str) -> bool:
        return kind in self.kinds()


ROUTES: Dict[str, Route] = {r.code: r for r in [
    Route("R1", "Induction furnace -> casting -> reheating -> rolling (indirect)",
          ("IF", "CCM_BILLET", "RHF_PUSHER", "MILL_TMT", "QUENCH"),
          ("scrap", "dri", "pig_iron"), ("tmt_bar",), "indirect",
          "The most common Indian secondary-steel mini-mill."),
    Route("R2", "Induction furnace -> casting -> direct (hot charge) rolling",
          ("IF", "CCM_BILLET", "MILL_TMT", "QUENCH"),
          ("scrap", "dri", "pig_iron"), ("tmt_bar",), "direct",
          "Hot billet goes straight to the mill; reheating fuel largely avoided."),
    Route("R3", "Re-rolling mill only (purchased billet, indirect rolling)",
          ("RHF_PUSHER", "MILL_BAR"), ("billet",), ("bar_rod",), "indirect",
          "Standalone re-roller. Purchased-semi upstream factor dominates Scope 3."),
    Route("R4", "Melting and casting only (merchant billet maker)",
          ("IF", "CCM_BILLET"), ("scrap", "dri", "pig_iron"), ("billet",), "n/a"),
    Route("R5", "Ingot route re-rolling (soaking pit)",
          ("INGOT", "SOAKING_PIT", "MILL_BAR"), ("ingot", "scrap"), ("bar_rod",), "indirect",
          "Older cluster configuration; lower casting yield."),
    Route("R6", "EAF -> casting -> reheating -> rolling",
          ("EAF", "CCM_BILLET", "RHF_WALKING", "MILL_TMT", "QUENCH"),
          ("scrap", "dri", "pig_iron", "hot_metal"), ("tmt_bar",), "indirect"),
    Route("R7", "EAF -> LRF -> casting -> rolling (alloy / quality steel)",
          ("EAF", "LRF", "CCM_BLOOM", "RHF_WALKING", "MILL_SECTION"),
          ("scrap", "dri", "pig_iron", "ferro_alloy"), ("section",), "indirect",
          "Secondary steelmaking with refining; alloy additions matter for Scope 3."),
    Route("R8", "EAF -> AOD -> casting -> rolling (stainless / special steel)",
          ("EAF", "AOD", "CCM_BLOOM", "RHF_WALKING", "MILL_BAR"),
          ("scrap", "ferro_alloy"), ("bar_rod",), "indirect",
          "High-alloy: ferro-chrome and ferro-nickel dominate the footprint."),
    Route("R9", "IF -> LRF -> casting -> rolling (quality long products)",
          ("IF", "LRF", "CCM_BILLET", "RHF_PUSHER", "MILL_WIRE"),
          ("scrap", "dri", "ferro_alloy"), ("wire_rod",), "indirect"),
    Route("R10", "Flat products - strip mill from purchased slab or coil",
          ("RHF_WALKING", "MILL_STRIP"), ("slab", "hr_coil"), ("hr_strip",), "indirect"),
    Route("R11", "Cold rolling from purchased HR coil",
          ("CRM", "HEAT_TREAT"), ("hr_coil",), ("cr_coil",), "n/a"),
    Route("R12", "Downstream only - wire drawing / galvanising / pipe",
          ("WIRE_DRAW", "GALV", "PIPE"), ("wire_rod", "hr_coil", "zinc"),
          ("wire", "galvanised_product", "pipe"), "n/a",
          "No melting or rolling; purchased-semi upstream is nearly the whole footprint."),
]}

# Utility modules a plant may add to any route
OPTIONAL_UTILITIES = ["DG", "CPP", "SOLAR", "PG_PLANT", "O2_PLANT", "BOILER"]


def build_route(code: str, extra_modules: Sequence[str] = ()) -> Route:
    """Return a route, optionally with additional modules (e.g. utilities)."""
    if code not in ROUTES:
        raise KeyError(f"unknown route '{code}'. Available: {sorted(ROUTES)}")
    base = ROUTES[code]
    if not extra_modules:
        return base
    unknown = [m for m in extra_modules if m not in MODULES]
    if unknown:
        raise KeyError(f"unknown module(s): {unknown}")
    return Route(base.code, base.label, tuple(base.modules) + tuple(extra_modules),
                 base.feedstock, base.products, base.rolling_mode, base.note)


def required_fields(route: Route) -> Dict[str, List[str]]:
    """
    Field schema implied by a route: which materials and carriers each module
    needs. Drives the data-entry form so plants see only relevant inputs.
    """
    out: Dict[str, List[str]] = {}
    for m in route.module_objs:
        fields = [f"mat_{x}" for x in m.materials] + [f"fuel_{x}" for x in m.carriers]
        if m.kind in ("MELTING", "REFINING", "CASTING", "ROLLING", "DOWNSTREAM"):
            fields += ["production_t", "input_charged_t"]
        if m.kind == "MELTING":
            fields += ["slag_t", "dust_t", "c_pct_product"]
        if m.kind == "ROLLING":
            fields += ["scale_t"]
        if m.kind == "REHEATING":
            fields += ["stock_charged_t", "idle_hours"]
        out[m.code] = fields
    return out


def route_summary() -> List[dict]:
    return [
        {"code": r.code, "label": r.label, "modules": " -> ".join(r.modules),
         "feedstock": ", ".join(r.feedstock), "products": ", ".join(r.products),
         "rolling_mode": r.rolling_mode}
        for r in ROUTES.values()
    ]
