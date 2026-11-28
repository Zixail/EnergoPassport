import copy
import json
import unittest
from unittest.mock import patch

from data.generate_seed import generate_dataset
from ml.integration_pipeline import analyze_dataset
from ml.result_views import build_result_view
from ml.tests import test_integration_pipeline
from sklearn.ensemble import IsolationForest


class ResultViewsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = generate_dataset(office_count=3)
        cls.result = analyze_dataset(cls.data)
        cls.ids = [o['id'] for o in cls.data['post_offices']]

    def test_full_and_no_mutation(self):
        before = copy.deepcopy(self.result)
        view = build_result_view(self.result, profile='full')
        self.assertEqual(view, self.result)
        self.assertIsNot(view, self.result)
        view['warnings'].append('changed')
        self.assertEqual(self.result, before)

    def test_summary_counts_and_unavailable(self):
        result = copy.deepcopy(self.result)
        result['warnings'].append('important warning')
        view = build_result_view(result)
        self.assertEqual(view['office_count'], 3)
        self.assertEqual(view['observation_count'], result['feature_summary']['observations'])
        self.assertIsNone(view['isolation_forest_by_resource_status'])
        self.assertEqual(view['module_status']['passport_benchmark']['status'], 'unavailable')
        self.assertEqual(view['warnings'], result['warnings'])
        self.assertEqual(view['limitations'], result['limitations'])
        self.assertNotIn('recommendations', view)
        self.assertNotIn('statistical_predictions', view)
        self.assertNotIn('total_savings', view)
        json.dumps(view, allow_nan=False)

    def test_office_filters_and_unknown(self):
        before = copy.deepcopy(self.result)
        view = build_result_view(self.result, profile='office', office_id=self.ids[0])
        self.assertEqual(view['office_status'], 'available')
        self.assertIsNone(view['isolation_forest_predictions'])
        for key in ('statistical_predictions', 'recommendations', 'economic_baselines'):
            self.assertTrue(all(r['office_id'] == self.ids[0] for r in view[key]))
        self.assertTrue(all(i.get('office_id') == self.ids[0] or
                            (i.get('entity_type') == 'post_offices' and i.get('entity_id') == self.ids[0])
                            for i in view['data_quality_issues']))
        self.assertEqual(build_result_view(self.result, profile='office', office_id=9999999)['office_status'],
                         'unknown_or_unavailable')
        self.assertEqual(self.result, before)
        json.dumps(view, allow_nan=False)

    def test_none_and_unknown_not_fabricated(self):
        result = copy.deepcopy(self.result)
        result['data_quality'] = None
        result['feature_summary'] = None
        result['economic_summary'] = None
        result['module_status']['recommendations'] = {'status': 'error', 'reason': 'ValueError'}
        summary = build_result_view(result)
        self.assertIsNone(summary['office_count'])
        self.assertIsNone(summary['economic_estimate_count'])
        self.assertIsNone(summary['data_quality_summary'])
        view = build_result_view(result, profile='office', office_id=self.ids[0])
        self.assertIsNone(view['data_quality_issues'])
        self.assertIsNone(view['recommendations'])
        self.assertIsNone(view['economic_baselines'])

    def test_nullable_groups_and_no_savings_total(self):
        result = copy.deepcopy(self.result)
        result['recommendations'] = [
            {'recommendation_type': None, 'applicability_status': None, 'estimated_annual_savings_rub': 100},
            {'recommendation_type': None, 'applicability_status': None, 'estimated_annual_savings_rub': 100},
        ]
        summary = build_result_view(result)
        self.assertEqual(summary['economic_estimate_count'], 2)
        group = summary['recommendations_by_type_applicability'][0]
        self.assertIsNone(group['recommendation_type'])
        self.assertIsNone(group['applicability_status'])
        self.assertNotIn('annual_savings_rub', summary)
        json.dumps(summary, allow_nan=False)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            build_result_view(self.result, profile='wrong')
        with self.assertRaises(ValueError):
            build_result_view(self.result, profile='office')

    def test_if_modes_do_not_train(self):
        test_integration_pipeline.PipelineTests.setUpClass()
        with patch.object(IsolationForest, 'fit', side_effect=AssertionError('must not fit')):
            for mode in ('raw', 'directional'):
                result = analyze_dataset(test_integration_pipeline.PipelineTests.data, isolation_forest_bundle=test_integration_pipeline.PipelineTests.bundle,
                                         config={'isolation_forest': {'mode': mode}})
                self.assertEqual(result['module_status']['isolation_forest']['status'], 'ok')
                self.assertEqual(result['module_status']['isolation_forest']['configuration']['mode'], mode)
                self.assertTrue(all(p['model_name'] == 'isolation_forest_' + mode
                                    for p in result['isolation_forest_predictions']))
        with self.assertRaises(ValueError):
            analyze_dataset(self.data, config={'isolation_forest': {'mode': 'invalid'}})


if __name__ == '__main__':
    unittest.main()
