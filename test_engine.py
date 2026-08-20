"""
Test suite for the GreenSteel engine.

Every defect identified in the two review documents has a test here, so
that a regression is caught automatically rather than by manual probing.
"""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from greensteel import (  # noqa: E402
    FactorSet, DEFAULT_FACTORS, CO2_PER_C, ROUTES, MODULES, build_route,
    PlantConfig, PlantData, PeriodData, ModulePeriodData, Q, Provenance, parse_value,
    calculate_plant, calculate_period, carbon_mass_balance, fuel_combustion_co2e,
    fuel_energy_gcal, validate, describe, find_outliers, Severity, tornado,
    monte_carlo, report_precision, normalise_sec,
    life_cycle_cost, macc, solar_sweep, Intervention, CapitalItem, OperatingItem,
    EconomicAssumptions, SolarAssumptions, INR, AUD_MARKET, crf, annuity_factor,
    fisher_real_rate,
)
from greensteel.demo import demo_plant  # noqa: E402


# ==========================================================================
# 1. Missing data must never become zero  (review finding D1)
# ==========================================================================
class TestMissingData:
    @pytest.mark.parametrize("raw", [None, "", "n.a.", "N/A", "nil", "-", "NM", "  "])
    def test_na_tokens_parse_to_none(self, raw):
        assert parse_value(raw) is None

    def test_zero_is_preserved_as_zero(self):
        assert parse_value(0) == 0.0
        assert parse_value("0") == 0.0

    def test_blank_quantity_is_missing_not_zero(self):
        q = Q(None)
        assert q.is_missing and q.canonical() is None and q.or_zero() == 0.0

    def test_blank_water_gives_none_not_zero_intensity(self):
        plant = demo_plant("R1")
        for p in plant.periods:
            p.water_intake_m3 = Q(None, "m3", "water_m3")
        res = calculate_plant(plant)
        assert all(p.kpis["water_intensity_m3_t"] is None for p in res.periods), \
            "missing water must read n.a., never 0.00 m3/t (which looks like excellence)"

    def test_missing_production_gives_none_intensity(self):
        plant = demo_plant("R1")
        for p in plant.periods:
            for m in p.modules.values():
                m.production = Q(None)
        res = calculate_plant(plant)
        assert res.intensity is None

    def test_provenance_flag_set_on_missing(self):
        assert Q("n.a.").provenance == Provenance.MISSING
        assert Q(5).provenance == Provenance.MEASURED


# ==========================================================================
# 2. Carbon mass balance  (critique finding E1 - the central correction)
# ==========================================================================
class TestCarbonMassBalance:
    def _melt(self, **kw):
        m = ModulePeriodData(
            module_code="IF",
            production=Q(kw.get("steel", 1000)),
            slag=Q(kw.get("slag", 22)),
            dust=Q(kw.get("dust", 8)),
            c_pct_product=kw.get("c_product", 0.20),
            materials={"scrap": Q(kw.get("scrap", 1000)),
                       "carburiser": Q(kw.get("carb", 9))},
        )
        return m

    def test_balance_is_in_minus_out_not_in_alone(self):
        fx = FactorSet()
        cb = carbon_mass_balance(self._melt(), fx)
        c_in = 1000 * fx["c_scrap"] / 100 + 9 * fx["c_carburiser"] / 100
        c_out = 1000 * 0.20 / 100 + 22 * fx["c_slag"] / 100 + 8 * fx["c_dust"] / 100
        assert cb.c_in == pytest.approx(c_in)
        assert cb.c_out == pytest.approx(c_out)
        assert cb.oxidised == pytest.approx(c_in - c_out)
        assert cb.co2 == pytest.approx((c_in - c_out) * CO2_PER_C)

    def test_charging_all_input_carbon_would_overstate(self):
        """The discarded method (all input carbon oxidised) must read higher."""
        fx = FactorSet()
        cb = carbon_mass_balance(self._melt(), fx)
        assert cb.c_in * CO2_PER_C > cb.co2

    def test_overstatement_is_large_for_a_scrap_only_charge(self):
        """
        Without carburiser almost all charge carbon leaves in the steel, so
        charging it as oxidised overstates severely. This is the error the
        expert critique quantified on the demonstration plant.
        """
        fx = FactorSet()
        cb = carbon_mass_balance(self._melt(carb=0), fx)
        assert cb.c_in * CO2_PER_C > cb.co2 * 5

    def test_carbon_retained_in_product_is_credited(self):
        fx = FactorSet()
        low = carbon_mass_balance(self._melt(c_product=0.05), fx)
        high = carbon_mass_balance(self._melt(c_product=0.45), fx)
        assert high.co2 < low.co2, "more carbon retained in steel means less oxidised"

    def test_carburiser_increases_emissions(self):
        fx = FactorSet()
        without = carbon_mass_balance(self._melt(carb=0), fx)
        with_ = carbon_mass_balance(self._melt(carb=9), fx)
        assert with_.co2 > without.co2
        expected = 9 * fx["c_carburiser"] / 100 * CO2_PER_C
        assert (with_.co2 - without.co2) == pytest.approx(expected)

    def test_negative_balance_is_flagged_and_floored(self):
        fx = FactorSet()
        # very high product carbon, no carburiser -> outputs exceed inputs
        cb = carbon_mass_balance(self._melt(carb=0, c_product=2.0), fx)
        assert cb.co2 == 0.0
        assert not cb.closed and "does not close" in cb.warning

    def test_mill_certificate_overrides_default(self):
        fx = FactorSet()
        m = self._melt()
        m.c_pct_product = None
        default_cb = carbon_mass_balance(m, fx)
        m.c_pct_product = fx["c_liquid_steel"]
        same = carbon_mass_balance(m, fx)
        assert default_cb.co2 == pytest.approx(same.co2)

    def test_stoichiometric_ratio(self):
        assert CO2_PER_C == pytest.approx(44 / 12)


# ==========================================================================
# 3. Fuel combustion, NCV basis, CO2e and biogenic  (E5, E6)
# ==========================================================================
class TestFuels:
    def test_ncv_defaults_are_net_not_gross(self):
        fx = FactorSet()
        assert fx["ncv_png"] < 11500, "PNG must be NCV (~10700), not GCV (~11900)"
        assert fx["ncv_diesel"] < 9000
        assert fx["ncv_lpg"] < 11300

    def test_energy_conversion_units(self):
        fx = FactorSet()
        # 1 t coal at 5000 kcal/kg = 5 Gcal
        assert fuel_energy_gcal("coal", 1.0, fx) == pytest.approx(5.0)
        # 1000 L diesel at 8900 kcal/L = 8.9 Gcal
        assert fuel_energy_gcal("diesel", 1000.0, fx) == pytest.approx(8.9)

    def test_co2e_includes_ch4_and_n2o_when_enabled(self):
        fx = FactorSet()
        with_gases, _ = fuel_combustion_co2e("coal", 100, fx, include_ch4_n2o=True)
        co2_only, _ = fuel_combustion_co2e("coal", 100, fx, include_ch4_n2o=False)
        assert with_gases > co2_only

    def test_gwp_set_changes_result(self):
        ar5, _ = fuel_combustion_co2e("coal", 100, FactorSet("AR5"), True)
        ar6, _ = fuel_combustion_co2e("coal", 100, FactorSet("AR6"), True)
        assert ar5 != ar6, "AR5 and AR6 must give different CO2e"

    def test_biogenic_co2_excluded_from_fossil_total_but_reported(self):
        """
        IPCC treatment: biogenic CO2 is a memo item, but CH4 and N2O from
        biomass combustion DO count in the inventory. So the fossil-equivalent
        figure is small and non-zero, and disappears when CH4/N2O are off.
        """
        fx = FactorSet()
        with_gases, biogenic = fuel_combustion_co2e("biomass", 100, fx, True)
        co2_only, _ = fuel_combustion_co2e("biomass", 100, fx, False)
        assert co2_only == pytest.approx(0.0), "no fossil CO2 from biomass"
        assert with_gases > 0, "CH4 and N2O from biomass are still counted"
        assert biogenic > with_gases, "biogenic CO2 is the larger, separate stream"
        assert biogenic > 0, "biogenic CO2 must be reported, not silently dropped"

    def test_unknown_fuel_returns_zero_not_error(self):
        assert fuel_energy_gcal("unobtainium", 100, FactorSet()) == 0.0


# ==========================================================================
# 4. Scope 2: dual reporting, exports, RECs  (C6, E7)
# ==========================================================================
class TestScope2:
    def test_solar_is_zero_when_attributes_retained(self):
        plant = demo_plant("R1")
        res = calculate_plant(plant)
        assert res.scope2_market == pytest.approx(res.scope2_location)

    def test_selling_recs_removes_the_solar_claim(self):
        plant = demo_plant("R1")
        for p in plant.periods:
            p.renewable_attributes_retained = False
        res = calculate_plant(plant)
        assert res.scope2_market > res.scope2_location, \
            "if RECs are sold the market-based figure cannot claim the solar"
        assert any("RECs" in w for w in res.warnings())

    def test_negative_grid_import_does_not_create_negative_scope2(self):
        plant = demo_plant("R1")
        plant.periods[0].grid_import_kwh = Q(-50000, "kWh", "energy_kWh")
        res = calculate_plant(plant)
        assert res.periods[0].scope2_location >= 0

    def test_td_losses_appear_in_scope3(self):
        res = calculate_plant(demo_plant("R1"))
        assert any("td_losses" in k for k in res.periods[0].scope3_detail)


# ==========================================================================
# 5. Scope 3  (E3, E8)
# ==========================================================================
class TestScope3:
    def test_purchased_dri_carries_upstream_burden(self):
        plant = demo_plant("R1")
        base = calculate_plant(plant).scope3
        for p in plant.periods:
            p.modules["IF"].materials["dri"] = Q(0)
        lower = calculate_plant(plant).scope3
        assert base > lower, "DRI must contribute upstream emissions (critique E3)"

    def test_scrap_is_zero_burden_under_cut_off(self):
        assert DEFAULT_FACTORS["up_scrap"] == 0.0

    def test_internal_returns_carry_no_upstream(self):
        plant = demo_plant("R1")
        before = calculate_plant(plant).scope3
        for p in plant.periods:
            p.modules["IF"].materials["return_scrap"] = Q(9999)
        after = calculate_plant(plant).scope3
        assert after == pytest.approx(before), \
            "own returns are recirculation, not a purchase"

    def test_transport_included_when_enabled(self):
        plant = demo_plant("R3")
        with_t = calculate_plant(plant).scope3
        plant.config.include_transport = False
        without_t = calculate_plant(plant).scope3
        assert with_t > without_t

    def test_rerolling_scope3_dominated_by_purchased_semis(self):
        res = calculate_plant(demo_plant("R3"))
        contrib = res.contribution()
        top = next(iter(contrib))
        assert "billet" in top.lower(), f"expected billet to dominate, got {top}"

    def test_generic_billet_factor_is_flagged_as_national_blend(self):
        note = DEFAULT_FACTORS.meta("up_billet_generic").note
        assert "supplier" in note.lower()
        assert DEFAULT_FACTORS.meta("up_billet_generic").uncertainty >= 0.3


# ==========================================================================
# 6. Routes  (all melting options, secondary steelmaking, downstream)
# ==========================================================================
class TestRoutes:
    def test_all_routes_calculate_without_error(self):
        for code in ROUTES:
            plant = demo_plant(code)
            res = calculate_plant(plant)
            assert res.total >= 0, f"route {code} failed"

    def test_if_and_eaf_both_available(self):
        assert MODULES["IF"].kind == "MELTING"
        assert MODULES["EAF"].kind == "MELTING"

    def test_secondary_steelmaking_modules_present(self):
        for code in ("LRF", "AOD", "VD", "ESR"):
            assert MODULES[code].kind == "REFINING"

    def test_downstream_and_flats_covered(self):
        kinds = {m.kind for m in MODULES.values()}
        assert "DOWNSTREAM" in kinds
        assert any(m.code == "MILL_STRIP" for m in MODULES.values())
        assert any(m.code == "CRM" for m in MODULES.values())

    def test_direct_rolling_uses_less_fuel_than_indirect(self):
        direct = calculate_plant(demo_plant("R2"))
        indirect = calculate_plant(demo_plant("R1"))
        assert direct.scope1 < indirect.scope1, \
            "hot charging must avoid reheating-furnace fuel"

    def test_eaf_consumes_electrodes(self):
        plant = demo_plant("R6")
        assert plant.periods[0].modules["EAF"].material("electrode") > 0

    def test_route_field_schema_matches_modules(self):
        from greensteel import required_fields
        fields = required_fields(build_route("R1"))
        assert "IF" in fields and any("carburiser" in f for f in fields["IF"])
        assert "RHF_PUSHER" in fields

    def test_extra_utility_modules_can_be_attached(self):
        r = build_route("R3", ["SOLAR", "DG"])
        assert "SOLAR" in r.modules and "DG" in r.modules

    def test_unknown_route_raises(self):
        with pytest.raises(KeyError):
            build_route("R999")


# ==========================================================================
# 7. Edge cases from the stress test
# ==========================================================================
class TestEdgeCases:
    def _empty_plant(self):
        cfg = PlantConfig(name="empty", route_code="R1")
        return PlantData(cfg, [PeriodData(period=m) for m in ("Apr", "May")])

    def test_all_blank_gives_none_not_perfect_score(self):
        res = calculate_plant(self._empty_plant())
        assert res.total == 0
        assert res.intensity is None, "a blank plant must not report 0.000 t/t"

    def test_energy_without_production(self):
        cfg = PlantConfig(name="x", route_code="R1")
        p = PeriodData(period="Apr", grid_import_kwh=Q(3_000_000, "kWh", "energy_kWh"))
        res = calculate_plant(PlantData(cfg, [p]))
        assert res.scope2_location > 0 and res.intensity is None

    def test_production_without_energy_is_flagged(self):
        plant = demo_plant("R1")
        for p in plant.periods:
            p.modules["IF"].electricity_kwh = Q(None, "kWh", "energy_kWh")
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert any("no electricity" in i.message for i in rep.issues)

    def test_dg_without_diesel_is_flagged(self):
        plant = demo_plant("R1")
        for p in plant.periods:
            p.modules["DG"].fuels = {}
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert any("DG generation" in i.message for i in rep.issues)

    def test_yield_above_100_percent_is_flagged(self):
        plant = demo_plant("R1")
        plant.periods[0].modules["MILL_TMT"].input_charged = Q(100)
        plant.periods[0].modules["MILL_TMT"].production = Q(150)
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert any("exceeds input" in i.message for i in rep.issues)

    def test_negative_quantity_is_flagged(self):
        plant = demo_plant("R1")
        plant.periods[0].modules["IF"].materials["scrap"] = Q(-500)
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert any("Negative" in i.message for i in rep.issues)

    def test_missing_carburiser_is_flagged(self):
        plant = demo_plant("R1")
        for p in plant.periods:
            p.modules["IF"].materials.pop("carburiser", None)
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert any("carburiser" in i.message.lower() for i in rep.issues)

    def test_unrealistic_slag_rate_is_flagged(self):
        plant = demo_plant("R1")
        for p in plant.periods:
            p.modules["IF"].slag = Q(p.modules["IF"].production.canonical() * 0.05)
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert any("Slag rate" in i.message for i in rep.issues)

    def test_keying_error_shows_up_as_outlier(self):
        plant = demo_plant("R1")
        plant.periods[5].modules["IF"].production = Q(40000)   # extra zero
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert any(i.module == "statistics" for i in rep.issues)


# ==========================================================================
# 8. KPIs
# ==========================================================================
class TestKPIs:
    def test_yield_uses_fresh_input_not_internal_returns(self):
        """Critique E11: returns must not inflate the denominator."""
        plant = demo_plant("R1")
        res = calculate_plant(plant)
        y = res.periods[0].kpis["metallic_yield_pct"]
        assert 85 < y < 100, f"metallic yield {y} should be plausible"

    def test_scale_loss_by_difference_is_reported(self):
        res = calculate_plant(demo_plant("R1"))
        assert res.periods[0].kpis["rolling_loss_by_difference_pct"] is not None
        k = res.periods[0].kpis
        assert k["rolling_loss_by_difference_pct"] > k["scale_loss_pct"], \
            "by-difference loss includes crop ends and cobbles, so exceeds pit-collected scale"

    def test_sec_normalisation_removes_charge_mix_effect(self):
        raw = [700.0, 650.0]
        dri = [20.0, 0.0]
        norm = normalise_sec(raw, dri)
        assert norm[0] < raw[0]
        assert abs(norm[0] - norm[1]) < abs(raw[0] - raw[1]), \
            "normalisation should reduce the apparent gap"

    def test_reheat_intensity_present_on_indirect_route(self):
        res = calculate_plant(demo_plant("R1"))
        assert res.periods[0].kpis["reheat_mcal_t"] > 0

    def test_intensity_is_per_final_product(self):
        res = calculate_plant(demo_plant("R1"))
        k = res.periods[0].kpis
        assert k["final_product_t"] == pytest.approx(
            res.periods[0].production["MILL_TMT"])


# ==========================================================================
# 9. Statistics honesty  (E10, E18)
# ==========================================================================
class TestStatistics:
    def test_quartiles_withheld_for_small_samples(self):
        st = describe([1, 2, 3])
        assert st.q1 is None and not st.quartiles_reliable
        assert "n=3" in st.note

    def test_quartiles_reported_at_twelve(self):
        st = describe(list(range(12)))
        assert st.quartiles_reliable and st.q1 is not None

    def test_outliers_not_reported_below_min_n(self):
        assert find_outliers([1, 2, 100], ["a", "b", "c"]) == []

    def test_outlier_detected_in_adequate_sample(self):
        vals = [10, 10.2, 9.8, 10.1, 9.9, 10.3, 9.7, 10.0, 500]
        found = find_outliers(vals, [str(i) for i in range(9)])
        assert found and found[0][1] == 500

    def test_describe_ignores_missing(self):
        st = describe([1.0, None, 3.0])
        assert st.n == 2

    def test_precision_follows_uncertainty(self):
        assert report_precision(0.888, 0.15) == "0.9 +/- 0.1"
        assert report_precision(None, 0.15) == "n.a."


# ==========================================================================
# 10. Sensitivity and uncertainty
# ==========================================================================
class TestSensitivity:
    def test_tornado_ranks_by_influence(self):
        t = tornado(demo_plant("R1"), delta_pct=20)
        swings = [r.swing_pct for r in t.rows]
        assert swings == sorted(swings, reverse=True)

    def test_grid_factor_dominates_for_induction_route(self):
        t = tornado(demo_plant("R1"))
        assert "Grid" in t.rows[0].parameter

    def test_billet_factor_dominates_for_reroller(self):
        t = tornado(demo_plant("R3"))
        assert "billet" in t.rows[0].parameter.lower()

    def test_monte_carlo_brackets_the_base_case(self):
        mc = monte_carlo(demo_plant("R1"), n=60, seed=1)
        lo, hi = mc.interval(90)
        assert lo < mc.base < hi
        assert mc.summary()["relative_uncertainty_pct"] > 0

    def test_monte_carlo_is_reproducible(self):
        a = monte_carlo(demo_plant("R1"), n=30, seed=7).mean
        b = monte_carlo(demo_plant("R1"), n=30, seed=7).mean
        assert a == pytest.approx(b)


# ==========================================================================
# 11. Economics  (E3, E13, E14, E15)
# ==========================================================================
class TestEconomics:
    def test_real_rate_below_nominal(self):
        assert fisher_real_rate(0.13, 0.05) < 0.13

    def test_crf_matches_annuity_reciprocal(self):
        assert crf(0.1, 20) == pytest.approx(1 / annuity_factor(0.1, 20))

    def test_capital_is_an_input_not_hardcoded(self):
        asm = EconomicAssumptions()
        small = life_cycle_cost([CapitalItem("plant", 1e7, 20)], [], 50000, 40000, asm)
        big = life_cycle_cost([CapitalItem("plant", 5e7, 20)], [], 50000, 40000, asm)
        assert big.annualised_inr > small.annualised_inr

    def test_carbon_price_raises_lcc(self):
        cap = [CapitalItem("plant", 2.5e8, 20)]
        op = [OperatingItem("energy", 3e8)]
        no_c = life_cycle_cost(cap, op, 50000, 40000, EconomicAssumptions())
        with_c = life_cycle_cost(cap, op, 50000, 40000,
                                 EconomicAssumptions(carbon_price_inr_per_t=2000))
        assert with_c.annualised_inr > no_c.annualised_inr
        assert 0 < with_c.carbon_cost_share < 1

    def test_accelerated_depreciation_reduces_cost(self):
        asm = EconomicAssumptions()
        normal = life_cycle_cost([CapitalItem("solar", 5e7, 25)], [], 1000, 0, asm)
        accel = life_cycle_cost(
            [CapitalItem("solar", 5e7, 25, accelerated=True)], [], 1000, 0, asm)
        assert accel.annualised_inr < normal.annualised_inr

    def test_intervention_npv_and_irr(self):
        iv = Intervention("solar", 5.5e7, 1.55e7, 1900, life_years=25)
        asm = EconomicAssumptions()
        assert iv.npv(asm) > 0
        assert 0 < iv.irr(asm) < 1

    def test_zero_capex_measure_has_no_payback(self):
        iv = Intervention("PPA", 0, 2.5e7, 3200)
        assert iv.simple_payback() is None, "0 years reads as instant return"

    def test_negative_abatement_cost_means_it_pays(self):
        iv = Intervention("VFDs", 4.5e6, 3.8e6, 380, life_years=15)
        assert iv.abatement_cost(EconomicAssumptions()) < 0

    def test_macc_adjusts_for_overlap(self):
        asm = EconomicAssumptions()
        ivs = [Intervention("efficiency", 8e6, 1.4e7, 1400),
               Intervention("solar", 5.5e7, 1.55e7, 1900, overlaps_with=("efficiency",))]
        rows = macc(ivs, asm, adjust_overlap=True)
        solar = next(r for r in rows if r["name"] == "solar")
        assert solar["co2_saved_t"] < solar["co2_saved_unadjusted_t"]

    def test_solar_sweep_payback_worsens_beyond_daylight_load(self):
        asm = EconomicAssumptions()
        sweep = solar_sweep(40_000_000, 8.5, 0.71, asm, SolarAssumptions(), 50000)
        low = next(r for r in sweep if r["re_share_pct"] == 30)
        high = next(r for r in sweep if r["re_share_pct"] == 100)
        assert high["utilisation_pct"] < low["utilisation_pct"]
        assert high["simple_payback_yr"] > low["simple_payback_yr"], \
            "payback must degrade at high share (prototype gave identical values)"

    def test_solar_lcoe_reflects_degradation_and_inverter(self):
        asm = EconomicAssumptions()
        base = solar_sweep(4e7, 8.5, 0.71, asm, SolarAssumptions(degradation=0.0,
                           inverter_replacement_year=99), 50000)[3]["lcoe_inr_per_kwh"]
        real = solar_sweep(4e7, 8.5, 0.71, asm, SolarAssumptions(), 50000)[3]["lcoe_inr_per_kwh"]
        assert real > base


# ==========================================================================
# 12. Currency  (review section 6)
# ==========================================================================
class TestCurrency:
    def test_conversion_is_presentation_only(self):
        res = calculate_plant(demo_plant("R1"))
        before = res.intensity
        _ = AUD_MARKET.convert(1_000_000)
        assert calculate_plant(demo_plant("R1")).intensity == pytest.approx(before), \
            "currency must never alter a physical result"

    def test_inr_is_identity(self):
        assert INR.convert(12345) == 12345

    def test_aud_market_and_ppp_differ(self):
        assert AUD_MARKET.convert(1e7) != __import__(
            "greensteel").AUD_PPP.convert(1e7)


# ==========================================================================
# 13. Factor library provenance  (E21)
# ==========================================================================
class TestFactors:
    def test_every_factor_has_source_and_vintage(self):
        for f in DEFAULT_FACTORS:
            assert f.source and f.vintage, f"{f.key} missing provenance"

    def test_override_records_tier_and_history(self):
        fx = FactorSet()
        fx.override("ncv_coal", 4200, source="site lab report Mar-26", tier=3)
        assert fx["ncv_coal"] == 4200
        assert fx.meta("ncv_coal").tier == 3
        assert "ncv_coal" in fx.overrides

    def test_unknown_factor_raises(self):
        with pytest.raises(KeyError):
            FactorSet()["not_a_factor"]

    def test_tier_summary_counts(self):
        assert sum(FactorSet().tier_summary().values()) == len(list(FactorSet()))

    def test_high_uncertainty_declared_for_weak_factors(self):
        fx = FactorSet()
        assert fx.meta("ncv_producer_gas").uncertainty >= 0.2
        assert fx.meta("up_dri_coal").uncertainty >= 0.3


# ==========================================================================
# 14. Regression: reference plant golden values
# ==========================================================================
class TestGoldenValues:
    def test_reference_plant_is_stable(self):
        """
        Locks the reference result. If the engine changes, this fails and the
        change must be justified - the protection the prototype never had.
        """
        res = calculate_plant(demo_plant("R1"))
        s = res.summary()
        assert s["intensity_tco2e_per_t"] == pytest.approx(1.056, abs=0.01)
        assert s["scope1_tco2e"] == pytest.approx(5351, rel=0.01)
        assert s["scope2_location_tco2e"] == pytest.approx(27259, rel=0.01)
        assert s["scope3_tco2e"] == pytest.approx(16011, rel=0.01)
        # boundary completeness: T&D losses and transport must be present
        assert "S3 td_losses" in res.contribution()
        assert "S3 transport_road" in res.contribution()

    def test_scopes_sum_to_total(self):
        res = calculate_plant(demo_plant("R1"))
        assert res.total == pytest.approx(
            res.scope1 + res.scope2_location + res.scope3)

    def test_contribution_sums_to_total(self):
        res = calculate_plant(demo_plant("R1"))
        assert sum(res.contribution().values()) == pytest.approx(res.total, rel=1e-6)


# ==========================================================================
# 15. Excel round trip  (E4: header matching, not column position)
# ==========================================================================
class TestExcelRoundTrip:
    def test_template_written_for_every_route(self, tmp_path):
        from greensteel import write_template
        for code in ROUTES:
            p = write_template(tmp_path / f"{code}.xlsx", code)
            assert p.exists()

    def test_round_trip_preserves_values(self, tmp_path):
        from greensteel import write_template, read_workbook
        from openpyxl import load_workbook
        p = write_template(tmp_path / "t.xlsx", "R1", "Test Plant")
        wb = load_workbook(p)
        ws = wb["IF"]
        col = next(j for j, c in enumerate(ws[2], start=1)
                   if c.value and "Production" in str(c.value))
        for i in range(3, 15):
            ws.cell(row=i, column=col, value=4000)
        wb.save(p)
        plant = read_workbook(p)
        assert plant.periods[0].modules["IF"].production.canonical() == 4000

    def test_import_survives_an_inserted_column(self, tmp_path):
        """The prototype matched by index and would silently misread here."""
        from greensteel import write_template, read_workbook
        from openpyxl import load_workbook
        p = write_template(tmp_path / "t2.xlsx", "R1")
        wb = load_workbook(p)
        ws = wb["IF"]
        col = next(j for j, c in enumerate(ws[2], start=1)
                   if c.value and "Production" in str(c.value))
        for i in range(3, 15):
            ws.cell(row=i, column=col, value=4000)
        ws.insert_cols(2)                       # user adds a column
        ws.cell(row=2, column=2, value="Operator remarks")
        wb.save(p)
        plant = read_workbook(p)
        assert plant.periods[0].modules["IF"].production.canonical() == 4000, \
            "header matching must survive an inserted column"

    def test_na_text_imports_as_missing_not_zero(self, tmp_path):
        from greensteel import write_template, read_workbook
        from openpyxl import load_workbook
        p = write_template(tmp_path / "t3.xlsx", "R1")
        wb = load_workbook(p)
        ws = wb["Site"]
        col = next(j for j, c in enumerate(ws[2], start=1)
                   if c.value and "Fresh water intake" in str(c.value))
        ws.cell(row=3, column=col, value="n.a.")
        wb.save(p)
        plant = read_workbook(p)
        assert plant.periods[0].water_intake_m3.is_missing

    def test_results_export(self, tmp_path):
        from greensteel import write_results
        from greensteel.demo import demo_plant
        plant = demo_plant("R1")
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        p = write_results(tmp_path / "out.xlsx", plant, res, rep)
        from openpyxl import load_workbook
        wb = load_workbook(p)
        assert {"Summary", "Monthly", "Contribution", "KPIs",
                "Data quality", "Factors"} <= set(wb.sheetnames)


# ==========================================================================
# 16. Dominant-factor warning and precision honesty
# ==========================================================================
class TestDominantFactorWarning:
    def test_reroller_is_warned_about_generic_billet_factor(self):
        plant = demo_plant("R3")
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R3"))
        assert any("generic national billet factor" in i.message for i in rep.issues), \
            "a plant whose footprint is mostly purchased billet must be told the " \
            "factor is a national blend, not its supplier"

    def test_integrated_plant_not_warned_about_billet(self):
        plant = demo_plant("R1")
        res = calculate_plant(plant)
        rep = validate(plant, res, build_route("R1"))
        assert not any("generic national billet" in i.message for i in rep.issues)

    def test_precision_gives_at_least_one_decimal(self):
        # band rounded to one significant figure, value matched to it
        assert report_precision(2.376, 0.40) == "2.4 +/- 1.0"
        assert report_precision(1.058, 0.12) == "1.1 +/- 0.1"
        assert report_precision(48720, 0.12) == "48720 +/- 6000"
        # never claims more precision than the uncertainty supports
        assert "0.888" not in report_precision(0.888, 0.15)


# ==========================================================================
# 17. Uncertainty must be honest for EVERY route
# ==========================================================================
class TestUncertaintyCoverage:
    def test_every_route_reports_material_uncertainty(self):
        """
        Regression: the Monte Carlo once sampled a curated factor list that
        omitted up_ingot, up_hr_coil and up_wire_rod, so routes dominated by
        those factors reported implausibly tight intervals. Sampling every
        declared-uncertain factor prevents that class of error returning.
        """
        for code in ROUTES:
            mc = monte_carlo(demo_plant(code), n=80, seed=3)
            rel = mc.summary()["relative_uncertainty_pct"]
            assert rel > 3.0, (
                f"route {code} reports only ±{rel:.1f}% uncertainty; its dominant "
                f"factor is probably not being sampled")

    def test_purchased_semi_routes_are_more_uncertain_than_integrated(self):
        integrated = monte_carlo(demo_plant("R1"), n=80, seed=3).summary()
        reroller = monte_carlo(demo_plant("R3"), n=80, seed=3).summary()
        assert (reroller["relative_uncertainty_pct"]
                > integrated["relative_uncertainty_pct"]), \
            "a plant relying on a generic purchased-semi factor must show more " \
            "uncertainty than one measuring its own process"

    def test_dominant_factor_is_in_the_oat_list(self):
        """Every route's largest source should map to a perturbable factor."""
        from greensteel.sensitivity import DEFAULT_SENSITIVITY_FACTORS
        labels = " ".join(l for _, l in DEFAULT_SENSITIVITY_FACTORS).lower()
        for code in ROUTES:
            res = calculate_plant(demo_plant(code))
            top = next(iter(res.contribution())).lower()
            token = ("grid" if "grid" in top else
                     "billet" if "billet" in top else
                     "ingot" if "ingot" in top else
                     "coil" if "coil" in top else
                     "wire rod" if "wire_rod" in top else
                     "dri" if "dri" in top else None)
            assert token is None or token in labels, \
                f"route {code}: dominant source '{top}' has no sensitivity entry"
