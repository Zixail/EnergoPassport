import copy
import unittest
from ml.what_if_simulator import simulate_measures, MEASURE_CATALOG


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.offices = [{'id': 1, 'area_sqm': 100, 'heating_source': 'central_tso', 'window_type': 'wood_old', 'has_cold_extension': True, 'monthly_visitors': 4000}]
        self.costs = {1: {'electricity': 100000, 'heat': 200000, 'cold_water': 10000}}

    def test_empty(self):
        r = simulate_measures([], {}, ['led_upgrade'])
        self.assertEqual((r['selected_offices_count'], r['total_capex_rub'], r['annual_saving_rub']), (0, 0, 0))

    def test_each_measure(self):
        self.assertEqual(set(MEASURE_CATALOG), {'led_upgrade', 'weather_automation', 'window_replacement', 'thermal_curtain', 'night_power_policy'})
        for code in MEASURE_CATALOG:
            with self.subTest(code=code):
                r = simulate_measures(self.offices, self.costs, [code], 1)
                self.assertEqual(r['breakdown'][0]['measure_code'], code)
                self.assertGreater(r['total_capex_rub'], 0)
                self.assertGreater(r['annual_saving_rub'], 0)
                self.assertAlmostEqual(r['payback_months'], 12 * r['total_capex_rub'] / r['annual_saving_rub'], delta=0.051)
                for resource, saving in r['savings_by_resource_rub'].items():
                    self.assertGreaterEqual(saving, 0)
                    self.assertLessEqual(saving, self.costs[1][resource])

    def test_combination_and_scaling(self):
        codes = list(MEASURE_CATALOG)
        before = copy.deepcopy((self.offices, self.costs, codes))
        r = simulate_measures(self.offices, self.costs, codes, 10)
        self.assertEqual(r, simulate_measures(self.offices, self.costs, codes, 10))
        self.assertEqual((self.offices, self.costs, codes), before)
        self.assertGreaterEqual(r['total_capex_rub'], 0)
        self.assertGreaterEqual(r['annual_saving_rub'], 0)
        self.assertEqual(r['scaled_capex_rub'], 10 * r['total_capex_rub'])
        self.assertEqual(r['scaled_annual_saving_rub'], 10 * r['annual_saving_rub'])
        for resource, saving in r['savings_by_resource_rub'].items(): self.assertLessEqual(saving, self.costs[1][resource])
        individual = sum(simulate_measures(self.offices, self.costs, [c], 1)['annual_saving_rub'] for c in codes)
        self.assertLess(r['annual_saving_rub'], individual)

    def test_manual_led_calculation(self):
        r = simulate_measures(self.offices, self.costs, ['led_upgrade'], 1)
        self.assertEqual(r['annual_saving_rub'], 16500)
        self.assertEqual(r['total_capex_rub'], 41000)
