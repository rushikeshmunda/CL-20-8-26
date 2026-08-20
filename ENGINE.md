# GreenSteel — MSME steel footprint engine (Python core)

Reference calculation engine for carbon, energy, water and waste assessment of
Indian secondary-steel MSMEs. This is the **single source of truth** for the
calculations: the web dashboard and the Excel pack are validated against it,
not the other way round.

```
pip install openpyxl pytest
export PYTHONPATH=/path/to/gs

python -m greensteel routes                       # list production routes
python -m greensteel template R1 --out pack.xlsx  # route-specific data pack
python -m greensteel run pack.xlsx --out results.xlsx
python -m greensteel demo R3                      # synthetic demonstration
pytest tests/ -q                                  # 101 tests
```

---

## 1. Production routes

A route is a composition of process **modules**, so the data-entry form only
ever asks for fields the plant actually has.

| Code | Route | Rolling | Feedstock |
|---|---|---|---|
| R1 | Induction furnace → casting → reheating → rolling | indirect | scrap, DRI, pig iron |
| R2 | Induction furnace → casting → **direct (hot charge)** rolling | direct | scrap, DRI, pig iron |
| R3 | **Re-rolling mill only** (purchased billet) | indirect | billet |
| R4 | Melting and casting only (merchant billet) | n/a | scrap, DRI, pig iron |
| R5 | Ingot route re-rolling (soaking pit) | indirect | ingot, scrap |
| R6 | **EAF** → casting → reheating → rolling | indirect | scrap, DRI, pig iron, hot metal |
| R7 | EAF → **LRF** → casting → rolling (alloy / quality) | indirect | + ferro-alloys |
| R8 | EAF → **AOD** → casting → rolling (stainless) | indirect | + ferro-alloys |
| R9 | IF → LRF → casting → wire rod mill | indirect | scrap, DRI, ferro-alloys |
| R10 | Flats — strip mill from purchased slab or coil | indirect | slab, HR coil |
| R11 | Cold rolling from purchased HR coil | n/a | HR coil |
| R12 | Downstream only — wire drawing, galvanising, pipe | n/a | wire rod, HR coil, zinc |

Modules cover melting (IF, EAF), secondary steelmaking (LRF, AOD, VD, ESR),
casting (CCM billet/bloom/slab, ingot), reheating (pusher, walking beam,
soaking pit, induction heater), rolling (TMT, bar, wire rod, section, strip,
plate, cold), finishing (quench, heat treatment), downstream (wire drawing,
galvanising, pipe, bright bar) and utilities (DG, CPP, solar, producer gas,
oxygen, boiler). Any utility can be attached to any route.

---

## 2. Method

### Scope 1 = fuel combustion + carbon mass balance + flux calcination

The carbon term is a **mass balance**, not a factor multiplication:

```
CO2_carbon = (C_in − C_out) × 44/12

C_in  = scrap, returns, DRI, pig iron, hot metal, ferro-alloys,
        carburiser, consumed electrodes
C_out = carbon retained in liquid steel (mill test certificate),
        entrained in slag, and in collected dust
```

This corrects the most consequential error found in the earlier prototypes.
Charging *all* input carbon as oxidised over-states Scope 1 substantially,
because most of that carbon leaves dissolved in the steel. `carburiser` is a
first-class input — scrap-fed furnaces add 5–15 kg/t and it was previously
absent from the data model entirely.

If outputs exceed inputs the balance does not close: the result is floored at
zero and a CRITICAL data-quality issue is raised, because the usual cause is
unrecorded carburiser or a wrong product carbon percentage.

### Scope 2 = purchased grid electricity, dual reported

Location-based and market-based figures are both produced. On-site solar is
zero-rated **only** when the plant retains the attributes; if RECs are sold,
the market-based figure excludes the benefit and a warning is raised. Negative
grid import (net export) never produces negative Scope 2.

### Scope 3 = upstream of purchased inputs

Purchased materials, fuel upstream, transmission and distribution losses
(GHG Protocol Category 3) and inbound transport (Category 4). Scrap carries
zero burden under the declared cut-off approach.

### Greenhouse gases

CO₂, CH₄ and N₂O from combustion, reported as CO₂e with the GWP set named
(AR5 or AR6; default AR6). Biogenic CO₂ from biomass is reported as a
**separate memo item**, never netted into the fossil total — but CH₄ and N₂O
from biomass combustion do count, per IPCC.

---

## 3. Missing data

A blank is never a zero.

```python
Q(None).canonical()   # None  -> dependent KPIs read n.a.
Q(0).canonical()      # 0.0   -> a genuine measured zero
Q("n.a.").is_missing  # True
```

Blank, empty, `n.a.`, `nil`, `-` and `NM` all parse to missing. Ratios with a
missing numerator or denominator return `None`. Totals and statistics exclude
missing values and report the sample size actually used. This prevents the
failure where an unrecorded water month displayed 0.00 m³/t and looked like
outstanding performance.

---

## 4. Data quality

`validate()` runs plausibility, balance, dependency and statistical checks and
returns severity-graded issues with a suggested fix for each. It flags among
other things: a carbon balance that does not close; melting without carburiser;
DG generation without diesel; production without electricity; rolling without
reheating fuel on an indirect route; yields above 100%; negative quantities; a
slag rate implausible for the route; and — importantly — **when a generic
default factor dominates the result**:

> `purchased_billet is 90% of the footprint but uses the generic national
> billet factor (2.068 tCO₂/t), which is dominated by blast-furnace
> production. An induction-furnace billet is nearer 0.9–1.4.`

---

## 5. Statistics, uncertainty and precision

Statistics refuse to over-claim. Quartiles are withheld below 12 observations
and outlier screening below 8, with the sample size reported and screening
described as advisory rather than determinative. Outlier detection uses the
median absolute deviation, which is stable at small n where interquartile
fences are not.

* `tornado()` — one-at-a-time sensitivity, explicitly labelled a **local**
  method that cannot detect interactions.
* `monte_carlo()` — global propagation sampling every factor from the
  uncertainty declared in the library, returning a distribution and interval.
* `report_precision()` — formats to the precision the uncertainty supports, so
  `0.888` with ±15% prints as `0.9 +/- 0.1`.

---

## 6. Economics

`lcc.py` keeps real and nominal separate (Fisher conversion), takes capital
cost as an **input** rather than a constant, and models replacements, residual
values, tax and depreciation including accelerated depreciation on renewable
assets. NPV, IRR and levelised cost lead; simple payback is available but
returns `None` for zero-capex measures rather than the misleading `0 years`.

The MACC applies an **overlap adjustment** so that efficiency and renewable
measures do not both claim the same kilowatt-hour. The solar sweep replaces
the earlier arbitrary derate with a daylight-load-coincidence limit plus
banking losses, and includes degradation and inverter replacement, so payback
now degrades realistically at high renewable share.

Currency conversion happens only at presentation (`INR`, `AUD_MARKET`,
`AUD_PPP`) and can never alter a physical result — a property under test.

---

## 7. Factor library

85 factors, each carrying value, unit, **source, vintage, IPCC tier and
declared uncertainty**. Overriding a factor records the change and sets the
tier, so a verifier can see which numbers are site-measured (Tier 3) and which
are published defaults (Tier 1).

```python
fx = FactorSet(gwp_set="AR6")
fx.override("ncv_coal", 4200, source="site lab report Mar-26", tier=3)
fx.overrides   # {'ncv_coal': '5000.0 -> 4200 (site lab report Mar-26, tier 3)'}
```

---

## 8. Known boundaries and exclusions

Declared rather than silent:

* Impact category is climate change only. This is a **product carbon
  footprint with supplementary inventory indicators**, not a full ISO
  14040/44 LCA. Local air pollutants, water scarcity weighting and other
  impact categories are not yet quantified.
* Excluded: capital goods, refractory upstream beyond a single factor,
  fugitive emissions, occupational exposure, end-of-life.
* Water is volumetric; ISO 14046 scarcity characterisation is not applied.
* Job-work boundary follows operational control by default
  (`PlantConfig.job_work_rule`), which must be stated when comparing plants.
* Demonstration data in `demo.py` is **synthetic** — representative in
  magnitude, but not measurement. No figure from it belongs in a report as an
  empirical finding.

---

## 9. Layout

```
greensteel/
  factors.py      factor library with provenance, tier, uncertainty
  routes.py       modules and route compositions
  schema.py       input model, units, missing-value handling
  engine.py       emissions calculation (carbon mass balance)
  quality.py      validation, statistics, outliers, SEC normalisation
  sensitivity.py  tornado, Monte Carlo, precision reporting
  lcc.py          life-cycle costing, MACC, solar sweep, currency
  excel_io.py     header-matched import/export
  demo.py         synthetic plants for every route
  cli.py          command-line interface
tests/
  test_engine.py  101 tests
```
