import copy
import json
import unittest

from ml.evaluation import join_predictions, metrics
from ml.statistical_detector import detect_statistical_anomalies


def row(period, value=100, resource='electricity', **features):
    f = {'consumption':value, 'calendar_days':31, 'heating_degree_days':100, 'area_m2':100}
    f.update(features)
    return {'office_id':1, 'resource_code':resource, 'period':period, 'features':f,
            'metadata':{'completeness':'complete'}}


def predict(rows, **kwargs):
    return detect_statistical_anomalies({'rows':rows}, **kwargs)


class StatisticalTests(unittest.TestCase):
    def test_history_zero_mad_and_negative(self):
        rows = [row(f'2024-0{i}', 100) for i in range(1,5)]
        rows += [row('2024-05', 200), row('2024-06', 50)]
        result = predict(rows)
        self.assertEqual(result[0]['status'], 'insufficient_data')
        self.assertEqual(result[3]['status'], 'normal')
        p = result[4]
        self.assertEqual(p['status'], 'anomaly')
        self.assertIsNone(p['evidence']['historical']['robust_z'])
        self.assertEqual(p['expected_consumption'], 100)
        self.assertEqual(p['estimated_excess_consumption'], 100)
        self.assertIn('100.0%', p['explanation'])
        self.assertEqual(result[5]['estimated_excess_consumption'], 0)

    def test_zero_baseline_and_missing(self):
        rows = [row(f'2024-0{i}', 0) for i in range(1,5)]
        rows.append(row('2024-05', 10))
        p = predict(rows)[-1]
        self.assertEqual(p['status'], 'insufficient_data')
        self.assertIsNone(p['anomaly_score'])
        self.assertEqual(p['expected_consumption'], 0)
        self.assertEqual(p['estimated_excess_consumption'], 10)
        rows[-1]['metadata']['completeness'] = 'incomplete'
        p = predict(rows)[-1]
        self.assertIsNone(p['expected_consumption'])
        self.assertEqual(p['evidence'], {})

    def test_seasonal_days(self):
        rows = [row('2023-02', 280, calendar_days=28), row('2024-02', 290, calendar_days=29)]
        p = predict(rows)[-1]
        self.assertAlmostEqual(p['evidence']['seasonal']['expected'], 290)
        self.assertEqual(p['status'], 'normal')

    def test_climate_cold_winter_and_zero_hdd(self):
        rows = [row(f'2023-0{i}', 10, 'heat', heating_degree_days=100) for i in range(1,5)]
        rows += [row('2024-01', 20, 'heat', heating_degree_days=200),
                 row('2024-02', 40, 'heat', heating_degree_days=200),
                 row('2024-03', 0, 'heat', heating_degree_days=0)]
        result = predict(rows)
        self.assertAlmostEqual(result[4]['evidence']['seasonal']['expected'], 20)
        self.assertAlmostEqual(result[4]['evidence']['climate']['expected'], 20)
        self.assertEqual(result[4]['status'], 'normal')
        self.assertEqual(result[5]['status'], 'anomaly')
        self.assertNotIn('climate', result[6]['evidence'])
        self.assertNotIn('seasonal', result[6]['evidence'])

    def test_peer_engineering_and_gas(self):
        f = dict(peer_count=3, peer_median_per_m2=1, peer_mad_per_m2=.1, equipment_nominal_kwh=10)
        p = predict([row('2024-01', 200, **f)])[0]
        self.assertEqual(p['status'], 'anomaly')
        self.assertIn('engineering', p['evidence'])
        f['peer_count'] = 1
        p = predict([row('2024-01', 200, **f)])[0]
        self.assertEqual(p['status'], 'insufficient_data')
        self.assertIn('engineering', p['evidence'])
        gas = [row(f'2023-0{i}', 10, 'gas') for i in range(1,5)] + [row('2024-01', 50, 'gas')]
        self.assertEqual(predict(gas)[-1]['status'], 'insufficient_data')
        for r in gas: r['metadata']['gas_heating_confirmed'] = True
        self.assertEqual(predict(gas)[-1]['status'], 'anomaly')

    def test_causal_order_labels_json_and_evaluation(self):
        rows = [row(f'2024-0{i}', 100+i) for i in range(1,6)]
        expected = predict(rows)
        altered = copy.deepcopy(rows)
        altered[-1]['features']['consumption'] = 100000
        altered[0]['truth'] = {'baseline_consumption':-999}
        self.assertEqual(predict(altered)[:-1], expected[:-1])
        self.assertEqual(predict(list(reversed(rows))), expected)
        json.dumps(expected, allow_nan=False)
        truth = [dict(office_id=1, resource_code='electricity', period=r['period'], is_anomaly=False, excess_cost_rub=0) for r in rows]
        self.assertEqual(metrics(join_predictions(truth, expected))['coverage'], 2/5)

    def test_excluded_and_validation(self):
        item = {'office_id':1,'resource_code':'heat','period':'2024-01','reason':'no_usable_readings'}
        p = detect_statistical_anomalies({'rows':[], 'excluded':[item]})[0]
        self.assertEqual(p['status'], 'insufficient_data')
        with self.assertRaises(ValueError): predict([row('2024-01'),row('2024-01')])
        with self.assertRaises(ValueError): predict([], config={'anomaly_score':.2})

    def test_electric_heating_confirmed_uses_climate_instead_of_summer_rolling_median(self):
        # Summer months (650 kWh) vs winter electric heating (2000 kWh at 900 HDD) must NOT flag historical overconsumption
        rows = []
        prior_specs = [
            ('2025-11', 2020.0, 880.0),
            ('2026-05', 1350.0, 480.0),
            ('2026-06', 1050.0, 290.0),
            ('2026-07', 650.0, 170.0),
            ('2026-08', 660.0, 170.0),
            ('2026-09', 1240.0, 390.0),
            ('2026-10', 1620.0, 640.0),
            ('2026-11', 2000.0, 885.0),
        ]
        for per, val, hdd_v in prior_specs:
            r = row(per, val, 'electricity', heating_degree_days=hdd_v, area_m2=52.0)
            r['metadata']['electric_heating_confirmed'] = True
            rows.append(r)
        res = predict(rows)
        nov_26 = next(p for p in res if p['period'] == '2026-11')
        self.assertEqual(nov_26['status'], 'normal')
        self.assertFalse(nov_26['predicted_anomaly'])
        self.assertNotIn('historical', nov_26['evidence'])
        self.assertIn('seasonal', nov_26['evidence'])
        self.assertIn('climate', nov_26['evidence'])
