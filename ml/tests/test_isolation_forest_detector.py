import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ml.evaluation import join_predictions, metrics
from ml.feature_engineering import build_features
from ml.tests.test_feature_engineering import reduced
from ml.isolation_forest_detector import (FEATURES, fit_isolation_forest, predict_isolation_forest,
                                           save_model_bundle, load_model_bundle)


def row(i, value=10, resource='electricity', direction=.1):
    return {'office_id':i, 'resource_code':resource, 'period':'2026-01',
            'metadata':{'completeness':'complete'}, 'features':{'consumption':value,
            'consumption_per_m2':value/100, 'consumption_per_calendar_day':value/30,
            'historical_median_relative_deviation':direction, 'peer_relative_deviation':direction,
            'month_sin':0., 'month_cos':1.}}


class IsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.train={'rows':[row(i,10+(i%5)*.1) for i in range(60)]}
        cls.config={'min_train_samples':20,'n_estimators':30,'max_samples':32}
        cls.bundle=fit_isolation_forest(cls.train,config=cls.config)

    def test_fit_resource_and_missing_features(self):
        m=self.bundle['models']['electricity']
        self.assertNotIn('heat', self.bundle['models'])
        self.assertNotIn('consumption_to_nominal',m['features'])
        self.assertNotIn('office_id',m['features'])
        self.assertEqual(m['medians']['consumption_per_m2'], .102)
        self.assertEqual(self.bundle['training']['gas']['reason'],'insufficient_train')
        self.assertEqual(FEATURES['heat'][0], 'heat_kwh_per_m2')

    def test_no_fit_on_predict_batch_invariance_and_direction(self):
        normal=row(101,10.2); outlier=row(102,100); low=row(103,.001,direction=-.5)
        with patch.object(type(self.bundle['models']['electricity']['estimator']),'fit',side_effect=AssertionError):
            p=predict_isolation_forest(self.bundle,{'rows':[normal,outlier,low]})
        one=predict_isolation_forest(self.bundle,{'rows':[outlier]})[0]
        self.assertEqual(p[1]['anomaly_score'],one['anomaly_score'])
        self.assertGreater(p[1]['anomaly_score'],p[0]['anomaly_score'])
        self.assertTrue(p[1]['predicted_anomaly'])
        direction=predict_isolation_forest(self.bundle,{'rows':[outlier,low]},config={'mode':'directional'})
        self.assertTrue(direction[0]['predicted_anomaly'])
        self.assertFalse(direction[1]['predicted_anomaly'])
        self.assertFalse(direction[1]['direction_positive'])
        self.assertIsNone(direction[0]['expected_consumption'])
        self.assertIsNone(direction[0]['estimated_excess_consumption'])

    def test_unknown_direction_missing_and_reproducibility(self):
        outlier=row(101,100,direction=None)
        other=row(102,10,resource='gas')
        bad=row(103,10); bad['features']['consumption']=None
        inputs={'rows':[outlier,other,bad]}; original=copy.deepcopy(inputs)
        p=predict_isolation_forest(self.bundle,inputs,config={'mode':'directional'})
        self.assertEqual(p[0]['status'],'direction_unknown')
        self.assertFalse(p[0]['prediction_available'])
        self.assertEqual(p[1]['status'],'insufficient_data')
        self.assertEqual(p[2]['status'],'insufficient_data')
        self.assertEqual(inputs,original)
        self.assertEqual(p,predict_isolation_forest(self.bundle,inputs,config={'mode':'directional'}))
        json.dumps(p,allow_nan=False)

    def test_train_only_imputation_and_labels_ignored(self):
        outlier=row(101,100)
        del outlier['features']['consumption_per_m2']
        a=predict_isolation_forest(self.bundle,{'rows':[outlier]})
        outlier['truth']={'is_anomaly':True,'baseline_consumption':999999}
        outlier['features']['is_anomaly']=True
        self.assertEqual(a,predict_isolation_forest(self.bundle,{'rows':[outlier]}))
        altered=copy.deepcopy(self.train)
        for r in altered['rows']: r['features']['is_anomaly']=True
        second=fit_isolation_forest(altered,config=self.config)
        self.assertEqual(a,predict_isolation_forest(second,{'rows':[outlier]}))

    def test_insufficient_training_and_future_history(self):
        empty=fit_isolation_forest({'rows':[row(1)]},config=self.config)
        self.assertEqual(empty['models'],{})
        dataset=reduced(months=8,offices=1)
        before=build_features(dataset,config={'assume_single_meter':True})
        dataset['meter_readings'][-1]['consumption']=100000
        after=build_features(dataset,config={'assume_single_meter':True})
        old={'rows':[r for r in before['rows'] if r['period'] < '2023-08']}
        new={'rows':[r for r in after['rows'] if r['period'] < '2023-08']}
        self.assertEqual(predict_isolation_forest(self.bundle,old),predict_isolation_forest(self.bundle,new))

    def test_save_load_and_evaluation(self):
        features={'rows':[row(101,100)]}
        p=predict_isolation_forest(self.bundle,features)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'model.pkl'; save_model_bundle(self.bundle,path)
            with self.assertRaises(FileExistsError): save_model_bundle(self.bundle,path)
            restored=load_model_bundle(path)
            self.assertEqual(p,predict_isolation_forest(restored,features))
        truth=[{'office_id':101,'resource_code':'electricity','period':'2026-01','is_anomaly':True,'excess_cost_rub':100}]
        self.assertEqual(metrics(join_predictions(truth,p))['tp'],1)
