import copy
import json
import unittest
from unittest.mock import patch

from data.generate_seed import generate_dataset
from ml import integration_pipeline as pipeline
from ml.data_quality import validate_dataset
from ml.feature_engineering import build_features
from ml.isolation_forest_detector import fit_isolation_forest
from sklearn.ensemble import IsolationForest


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = generate_dataset(office_count=4)
        quality = validate_dataset(cls.data, config={'deduplicate_identical': True})
        features = build_features(cls.data, quality_report=quality)
        cls.bundle = fit_isolation_forest(features, config={'min_train_samples': 2, 'n_estimators': 5})

    def test_complete_and_once(self):
        original = copy.deepcopy(self.data)
        with patch.object(pipeline, 'validate_dataset', wraps=pipeline.validate_dataset) as quality, \
             patch.object(pipeline, 'build_features', wraps=pipeline.build_features) as features:
            result = pipeline.analyze_dataset(self.data)
            self.assertEqual(quality.call_count, 1)
            self.assertEqual(features.call_count, 1)
        self.assertEqual(original, self.data)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['module_status']['passport_benchmark']['status'], 'unavailable')
        self.assertEqual(result['module_status']['isolation_forest']['status'], 'unavailable')
        self.assertEqual(result['module_status']['recommendations']['status'], 'ok')
        self.assertEqual(result['office_ratings'], [])
        self.assertGreater(len(result['statistical_predictions']), 0)
        self.assertTrue(any(x['baseline_consumption'] is not None for x in result['economic_summary']['baselines']))
        json.dumps(result, allow_nan=False)

    def test_prefit_bundle_no_training_and_determinism(self):
        with patch.object(IsolationForest, 'fit', side_effect=AssertionError('training forbidden')):
            first = pipeline.analyze_dataset(self.data, isolation_forest_bundle=self.bundle)
            second = pipeline.analyze_dataset(self.data, isolation_forest_bundle=self.bundle)
        self.assertEqual(first, second)
        self.assertEqual(first['module_status']['isolation_forest']['status'], 'ok')
        self.assertTrue(any(p['prediction_available'] for p in first['isolation_forest_predictions']))

    def test_incompatible_bundle(self):
        result = pipeline.analyze_dataset(self.data, isolation_forest_bundle={'models': {}})
        self.assertEqual(result['module_status']['isolation_forest']['status'], 'error')
        self.assertEqual(result['module_status']['isolation_forest']['reason'], 'ValueError')
        self.assertEqual(result['module_status']['recommendations']['status'], 'ok')

    def test_corruption_and_null(self):
        data = copy.deepcopy(self.data)
        data['meter_readings'][0]['consumption'] = None
        result = pipeline.analyze_dataset(data)
        self.assertGreater(result['data_quality']['summary']['quarantined_readings'], 0)
        self.assertTrue(result['warnings'])
        self.assertTrue(any(p['anomaly_score'] is None for p in result['statistical_predictions']))
        json.dumps(result, allow_nan=False)

    def test_module_failure_does_not_trigger_fallback(self):
        with patch.object(pipeline, 'detect_statistical_anomalies', side_effect=ValueError('sensitive')), \
             patch.object(pipeline, 'generate_recommendations') as recommendation:
            result = pipeline.analyze_dataset(self.data)
        self.assertEqual(result['module_status']['statistical_detector'], {'status': 'error', 'reason': 'ValueError'})
        self.assertEqual(result['module_status']['recommendations']['status'], 'skipped')
        recommendation.assert_not_called()
        self.assertEqual(result['module_status']['economic_summary']['status'], 'ok')
        self.assertNotIn('sensitive', json.dumps(result))

    def test_empty_and_invalid_structure(self):
        result = pipeline.analyze_dataset({})
        self.assertEqual(result['status'], 'insufficient_data')
        self.assertEqual(result['module_status']['feature_engineering']['status'], 'insufficient_data')
        self.assertEqual(result['statistical_predictions'], [])
        with self.assertRaises(TypeError):
            pipeline.analyze_dataset([])
        with self.assertRaises(ValueError):
            pipeline.analyze_dataset({'meter_readings': {}})

    def test_hidden_truth_is_not_used(self):
        first = pipeline.analyze_dataset(self.data)
        data = copy.deepcopy(self.data)
        data['truth'] = [{'office_id': 1, 'label': 'secret'}]
        for office in data['post_offices']:
            office['anomaly_case'] = 'changed-hidden-label'
        self.assertEqual(first, pipeline.analyze_dataset(data))

    def test_feature_engineering_heating_base_config(self):
        res_20 = pipeline.analyze_dataset(
            self.data,
            config={'feature_engineering': {'heating_base_c': 20.0}},
        )
        self.assertEqual(res_20['module_status']['feature_engineering']['status'], 'ok')
        with self.assertRaises(ValueError):
            pipeline.analyze_dataset(self.data, config={'feature_engineering': 'invalid'})


if __name__ == '__main__':
    unittest.main()
