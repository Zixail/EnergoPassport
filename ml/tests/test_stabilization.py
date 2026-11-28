import json
import unittest
from unittest.mock import patch
from data.generate_seed import compute_annual_costs_by_office
from ml import passport_benchmark as benchmark
from ml.periods import window
from ml.what_if_simulator import _payback_months, simulate_measures


def row(period, meter=1, value=1):
    return {'office_id': 1, 'meter_id': meter, 'resource_code': 'electricity', 'period': period, 'consumption': value, 'cost_rub': 100}


class StabilizationTests(unittest.TestCase):
    def test_calendar_windows(self):
        periods = [f'{2024 + i // 12}-{i % 12 + 1:02}' for i in range(36)]
        for count in (12, 13, 24, 36):
            rows = [row(p) for p in periods[:count]]
            self.assertEqual(compute_annual_costs_by_office(rows)[1]['electricity'], 1200)
            self.assertEqual(window(rows), window(list(reversed(rows)))[::-1])
        self.assertEqual(len(window([row('2024-12'), row('2025-01')], '2025-01')), 2)
        self.assertEqual(len(window([row('2024-01'), row('2025-01')], '2025-01')), 1)
        self.assertEqual(window([]), [])
        self.assertEqual(window([row('bad'), row('2024-13')]), [])
        with self.assertRaises(ValueError): window([], 'invalid')

    def test_meters_and_duplicates(self):
        one = row('2025-01')
        self.assertEqual(compute_annual_costs_by_office([one, dict(one), row('2025-01', 2)])[1]['electricity'], 200)
        with self.assertRaises(ValueError): window([one, row('2025-01', 1, 2)])
        result = benchmark.analyze_network([{'id': 1}], [one, row('2025-01', 2)], [])
        self.assertEqual(result['office_ratings'][0]['specific_kwh_per_sqm'], .02)
        self.assertEqual(result['office_ratings'][0]['annual_cost_months_by_resource']['electricity'], 1)

    def test_invalid_and_missing_values(self):
        for value in (None, -1, float('nan'), float('inf')):
            r = benchmark.analyze_network([{'id': 1}], [row('2025-01', value=value)], [])
            self.assertEqual(r['office_ratings'][0]['available_metrics'], [])
            self.assertFalse(r['detected_anomalies'])
            json.dumps(r, allow_nan=False)
        r = benchmark.analyze_network([{'id': 1}], [row('2025-01', value=0)], [])
        self.assertEqual(r['office_ratings'][0]['available_metrics'], ['electricity'])

    def test_incomplete_forest_and_fallback(self):
        offices = [{'id': i} for i in range(1, 12)]
        rows = [dict(row('2025-01'), office_id=i) for i in range(1, 12)]
        with patch.object(benchmark, 'IsolationForest') as forest:
            r = benchmark.analyze_network(offices, rows, [])
            forest.assert_not_called()
        with patch.object(benchmark, 'np', None), patch.object(benchmark, 'IsolationForest', None):
            fallback = benchmark.analyze_network(offices, rows, [])
        self.assertEqual(r, fallback)
        json.dumps(r, allow_nan=False)

    def test_payback_internal_and_explicit_zero_cost(self):
        self.assertEqual(_payback_months(120000, 24000), 60)
        self.assertEqual(_payback_months(0, 1), 0)
        for capex, saving in ((1, 0), (0, 0), (1, -1), (None, 1), (1, None)):
            self.assertIsNone(_payback_months(capex, saving))
        result = simulate_measures([{'id': 1}], {1: {}}, ['led_upgrade'], 1)
        self.assertEqual(result['annual_saving_rub'], 0)
