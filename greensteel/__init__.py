"""GreenSteel: MSME steel carbon, energy, water and waste assessment engine."""
from .factors import FactorSet, DEFAULT_FACTORS, Factor, CO2_PER_C, GWP
from .routes import ROUTES, MODULES, Route, Module, build_route, required_fields, route_summary
from .schema import (PlantConfig, PlantData, PeriodData, ModulePeriodData,
                     Quantity, Q, Provenance, parse_value)
from .engine import (calculate_plant, calculate_period, carbon_mass_balance,
                     fuel_combustion_co2e, fuel_energy_gcal, PlantResult, PeriodResult,
                     CarbonBalance)
from .quality import validate, describe, find_outliers, Severity, QualityReport, normalise_sec
from .sensitivity import tornado, monte_carlo, report_precision
from .excel_io import write_template, read_workbook, write_results
from .lcc import (life_cycle_cost, macc, solar_sweep, Intervention, CapitalItem,
                  OperatingItem, EconomicAssumptions, SolarAssumptions,
                  Currency, INR, AUD_MARKET, AUD_PPP, crf, annuity_factor, fisher_real_rate)

__version__ = "2.0.0"
