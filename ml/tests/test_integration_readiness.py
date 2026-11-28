import copy
import json
import unittest
from unittest.mock import patch

from data.generate_seed import generate_dataset
from ml import data_quality, economic_data, feature_engineering, passport_benchmark, recommendation_engine
from ml.tests.test_economic_data import fixture


class IntegrationReadinessTests(unittest.TestCase):
    def setUp(self):
        self.data = generate_dataset(office_count=12)

    def test_legacy_and_disabled_forest(self):
        args = (self.data['post_offices'], self.data['office_equipment'],
                self.data['meter_readings'], self.data['tariffs'])
        legacy = passport_benchmark.analyze_network(*args)
        self.assertEqual(set(legacy), {'office_ratings', 'detected_anomalies', 'twin_benchmarks', 'network_summary'})
        with patch.object(passport_benchmark, 'IsolationForest') as forest:
            result = passport_benchmark.analyze_network(*args, enable_legacy_isolation_forest=False)
            forest.assert_not_called()
        self.assertEqual(result['metadata']['legacy_isolation_forest'], 'disabled')
        self.assertEqual(len(result['office_ratings']), 12)
        self.assertEqual(len(result['twin_benchmarks']), 12)
        self.assertTrue(any(v.get('peer_office_ids') for v in result['office_ratings']))
        json.dumps(result, allow_nan=False)

    def test_strict_refusal_and_no_fabricated_tariff_or_consumption(self):
        for consumption in (None, 0):
            data = copy.deepcopy(self.data)
            data['meter_readings'][0]['consumption'] = consumption
            with patch.object(passport_benchmark, 'IsolationForest') as forest:
                result = passport_benchmark.analyze_network(
                    data['post_offices'], data['office_equipment'], data['meter_readings'], [],
                    strict_data=True, enable_legacy_isolation_forest=False)
                forest.assert_not_called()
            self.assertEqual(result['metadata']['status'], 'unavailable')
            self.assertTrue(result['metadata']['reasons'])
            self.assertEqual(result['office_ratings'], [])
            self.assertEqual(result['network_summary'], {})
            json.dumps(result, allow_nan=False)
        # Economic baseline preserves the distinction even when the benchmark declines both.
        data = fixture()
        for reading in data['meter_readings']:
            if reading['resource_code'] == 'electricity':
                reading.update(consumption=0, reading_value=0, cost_rub=0)
        context = economic_data.prepare_economic_data(data)
        office_id = data['post_offices'][0]['id']
        self.assertEqual(economic_data.annual_baseline(context, office_id, 'electricity')['baseline_consumption'], 0)
        next(r for r in data['meter_readings'] if r['resource_code'] == 'electricity')['consumption'] = None
        context = economic_data.prepare_economic_data(data)
        self.assertIsNone(economic_data.annual_baseline(context, office_id, 'electricity')['baseline_consumption'])

    def test_orchestration_reuses_intermediates_and_scenarios(self):
        data = copy.deepcopy(self.data)
        equipment = copy.deepcopy(data['office_equipment'][0])
        equipment['id'] = max(item['id'] for item in data['office_equipment']) + 1
        equipment['category'] = 'it'
        data['office_equipment'].append(equipment)
        before = copy.deepcopy(data)
        config = {'scenarios': {
            'R01': {'base': {'quantity': 10, 'old_power_kw': .1, 'new_power_kw': .04,
                              'annual_hours': 2000, 'tariff': 6, 'capex': 18000, 'opex': 0}},
            'R02': {'base': {'quantity': 10, 'old_power_kw': .08, 'new_power_kw': .02,
                              'annual_hours': 1000, 'tariff': 6, 'capex': 3000, 'opex': 0}}}}
        with patch.object(data_quality, 'validate_dataset', wraps=data_quality.validate_dataset) as quality, \
             patch.object(feature_engineering, 'build_features', wraps=feature_engineering.build_features) as features:
            report = data_quality.validate_dataset(data, config={'deduplicate_identical': True})
            feature_result = feature_engineering.build_features(data, quality_report=report)
            with patch.object(economic_data, 'validate_dataset', side_effect=AssertionError('quality repeated')), \
                 patch.object(economic_data, 'build_features', side_effect=AssertionError('features repeated')):
                context = economic_data.prepare_economic_data(data, quality_report=report, feature_result=feature_result)
            with patch.object(recommendation_engine, 'prepare_economic_data', side_effect=AssertionError('economic repeated')), \
                 patch.object(recommendation_engine, 'build_features', side_effect=AssertionError('features repeated')):
                result = recommendation_engine.generate_recommendations(
                    data, feature_result=feature_result, statistical_predictions=[],
                    economic_context=context, config=config)
            self.assertEqual(quality.call_count, 1)
            self.assertEqual(features.call_count, 1)
        self.assertEqual(data, before)
        led = [r for r in result if r['catalog_id'] == 'R01' and r['estimated_savings']]
        it = [r for r in result if r['catalog_id'] == 'R02' and r['estimated_savings']]
        self.assertTrue(led)
        self.assertTrue(it)
        self.assertAlmostEqual(led[0]['estimated_annual_savings_rub'], 7200)
        self.assertAlmostEqual(led[0]['payback_months'], 30)
        self.assertAlmostEqual(it[0]['estimated_annual_savings_rub'], 3600)
        self.assertAlmostEqual(it[0]['payback_months'], 10)
        json.dumps(result, allow_nan=False)

    def test_report_structure_and_context_identity(self):
        report = data_quality.validate_dataset(self.data, config={'deduplicate_identical': True})
        features = feature_engineering.build_features(self.data, quality_report=report)
        with self.assertRaises(ValueError):
            economic_data.prepare_economic_data({'meter_readings': []}, quality_report=report, feature_result=features)
        context = economic_data.prepare_economic_data(self.data, quality_report=report, feature_result=features)
        with self.assertRaises(ValueError):
            recommendation_engine.generate_recommendations(copy.deepcopy(self.data), economic_context=context)

    def test_only_quality_reused(self):
        report = data_quality.validate_dataset(self.data, config={'deduplicate_identical': True})
        with patch.object(economic_data, 'validate_dataset', side_effect=AssertionError('quality repeated')), \
             patch.object(economic_data, 'build_features', wraps=economic_data.build_features) as features:
            economic_data.prepare_economic_data(self.data, quality_report=report)
            features.assert_called_once()

    def test_old_interfaces_still_work(self):
        context = economic_data.prepare_economic_data(self.data)
        result = recommendation_engine.generate_recommendations(self.data, statistical_predictions=[])
        self.assertIs(context['dataset'], self.data)
        self.assertIsInstance(result, list)


if __name__ == '__main__':
    unittest.main()
