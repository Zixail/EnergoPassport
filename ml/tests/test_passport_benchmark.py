import copy
import math
import unittest
from unittest.mock import patch
from data.generate_seed import generate_dataset
from ml import passport_benchmark as b


def run(d):
    return b.analyze_network(d['post_offices'], d['office_equipment'], d['meter_readings'], d['tariffs'])


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = generate_dataset()
        cls.result = run(cls.d)

    def test_heat(self):
        office = {'staff_count': 2, 'monthly_visitors': 2880}
        equipment = [{'quantity': 2, 'power_kw': 1, 'avg_hours_per_day': 12, 'heat_emission_ratio': 0.5}, {'power_kw': 100, 'condition_status': 'disabled'}]
        self.assertAlmostEqual(b.compute_internal_heat_kw(office, equipment), 0.86, places=3)

    def test_hdd(self):
        self.assertEqual(b.compute_hdd_month(5), 450)
        self.assertEqual(b.compute_hdd_month(25), 30)
        self.assertEqual(b.compute_hdd_month(5, 18), 390)

    def test_empty_single_small(self):
        self.assertEqual(b.analyze_network([]), {'office_ratings': [], 'detected_anomalies': [], 'twin_benchmarks': {}, 'network_summary': {}})
        for n in (1, 4):
            d = copy.deepcopy(self.d)
            d['post_offices'] = d['post_offices'][:n]
            result = run(d)
            self.assertEqual(len(result['office_ratings']), n)
            self.assertEqual(result['network_summary']['offices_count'], n)

    def test_full_result_and_finite(self):
        r = self.result
        self.assertEqual(set(r), {'office_ratings', 'detected_anomalies', 'twin_benchmarks', 'network_summary'})
        self.assertEqual(len(r['office_ratings']), 30)
        self.assertEqual(len(r['twin_benchmarks']), 30)
        def walk(value):
            if isinstance(value, float): self.assertTrue(math.isfinite(value))
            elif isinstance(value, dict):
                for v in value.values(): walk(v)
            elif isinstance(value, list):
                for v in value: walk(v)
        walk(r)
        for anomaly in r['detected_anomalies']:
            self.assertTrue(anomaly['recommended_action_ru'])
            self.assertGreaterEqual(anomaly['potential_saving_rub_year'], 0)

    def test_seven_demo_scenarios(self):
        codes = {a['anomaly_code'] for a in self.result['detected_anomalies']}
        self.assertTrue({'envelope_heat_loss', 'staff_microclimate_risk', 'illegal_tap_mining', 'water_leak', 'overheat_open_windows', 'warm_winter_trap', 'it_no_sleep'} <= codes)

    def test_reproducible_and_no_mutation(self):
        d = copy.deepcopy(self.d)
        before = copy.deepcopy(d)
        self.assertEqual(run(d), self.result)
        self.assertEqual(d, before)

    def test_signatures(self):
        d = self.d
        self.assertEqual(b.analyze_network(d['post_offices'], [], d['meter_readings'], d['tariffs']), b.analyze_network(d['post_offices'], d['meter_readings'], d['tariffs']))

    @unittest.skipIf(b.np is None or b.IsolationForest is None, 'NumPy или scikit-learn недоступен')
    def test_real_isolation_forest(self):
        with patch.object(b, 'IsolationForest', wraps=b.IsolationForest) as forest:
            result = run(self.d)
            forest.assert_called_once()
            self.assertEqual(result, self.result)

    def test_statistical_fallback(self):
        with patch.object(b, 'np', None), patch.object(b, 'IsolationForest', None):
            r = run(self.d)
            self.assertEqual(len(r['office_ratings']), 30)
            self.assertTrue(r['detected_anomalies'])
            self.assertEqual(r, run(self.d))
