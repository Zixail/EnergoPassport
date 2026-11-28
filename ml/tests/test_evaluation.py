import json
import unittest

from ml.evaluation import (baseline_predictions, join_predictions, metrics, calibrate_thresholds,
                           apply_threshold, event_metrics, rank_at_k)


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.truth = [dict(office_id=i, resource_code='heat', period='2026-01',
                           is_anomaly=y, excess_cost_rub=10 if y else 0)
                      for i, y in enumerate((True, True, False, False))]

    def test_counts_scores_and_economics(self):
        p = baseline_predictions(self.truth, 'random_ranking')
        for row, score, prediction in zip(p, (.9, .3, .8, .1), (True, False, True, False)):
            row.update(anomaly_score=score, predicted_anomaly=prediction)
        m = metrics(join_predictions(self.truth, p))
        self.assertEqual((m['tp'],m['fp'],m['tn'],m['fn']), (1,1,1,1))
        self.assertEqual(m['precision'], .5)
        self.assertEqual(m['recall'], .5)
        self.assertEqual(m['f1'], .5)
        self.assertEqual(m['f0_5'], .5)
        self.assertEqual(m['mcc'], 0)
        self.assertEqual(m['roc_auc'], .75)
        self.assertAlmostEqual(m['average_precision'], 5/6)
        self.assertEqual(m['economic_recall'], .5)
        json.dumps(m, allow_nan=False)

    def test_missing_and_degenerate(self):
        p = baseline_predictions(self.truth, 'always_normal')
        p[0].update(prediction_available=False, status='insufficient_data')
        m = metrics(join_predictions(self.truth, p))
        self.assertEqual(m['coverage'], .75)
        self.assertEqual(m['excluded_positive'], 1)
        self.assertEqual(m['insufficient_data'], 1)
        self.assertIsNone(m['precision'])
        self.assertIsNone(m['roc_auc'])
        self.assertIsNone(metrics(join_predictions(self.truth[2:], p[2:]))['recall'])

    def test_determinism_and_duplicate(self):
        p = baseline_predictions(self.truth, 'random_ranking')
        self.assertEqual(p, list(reversed(baseline_predictions(list(reversed(self.truth)), 'random_ranking'))))
        with self.assertRaises(ValueError):
            join_predictions(self.truth, p + p[:1])
        with self.assertRaises(ValueError):
            baseline_predictions(self.truth, 'catboost')

    def test_calibration_limits_and_test_guard(self):
        p=baseline_predictions(self.truth,'random_ranking')
        for x,s in zip(p,[.9,.7,.8,.1]): x['anomaly_score']=s
        pairs=join_predictions(self.truth,p)
        result=calibrate_thresholds(pairs,split='validation')
        self.assertEqual(result['balanced']['threshold'],.9)
        self.assertEqual(result['balanced']['fpr'],0)
        self.assertEqual(sum(x['predicted_anomaly'] for x in apply_threshold(p,.9)),1)
        with self.assertRaises(ValueError): calibrate_thresholds(pairs,split='test')
        for x in p: x['anomaly_score']=1
        result=calibrate_thresholds(join_predictions(self.truth,p),split='validation')
        self.assertTrue(result['conservative']['no_alerts'])
        self.assertTrue(result['balanced']['no_alerts'])
        self.assertIsNone(result['conservative']['threshold'])
        json.dumps(result,allow_nan=False)
        no_negatives=calibrate_thresholds(pairs[:2],split='validation')
        self.assertIsNone(no_negatives['balanced'])

    def test_top_k_and_direction(self):
        p=baseline_predictions(self.truth,'random_ranking')
        for x,s in zip(p,[.9,.7,.8,.1]): x['anomaly_score']=s
        ranks=rank_at_k(join_predictions(self.truth,p),ks=(1,2))
        self.assertEqual(ranks['1']['precision'],1)
        self.assertEqual(ranks['2']['economic_recall'],.5)
        p[0]['direction_positive']=None; p[1]['direction_positive']=False
        selected=apply_threshold(p,.6,directional=True)
        self.assertEqual(selected[0]['status'],'direction_unknown')
        self.assertFalse(selected[1]['predicted_anomaly'])

    def test_event_linkage_and_delay(self):
        t=[dict(office_id=1,resource_code='heat',period=f'2026-0{i}',is_anomaly=True,event_id=1,excess_cost_rub=10) for i in (1,2,3)]
        t.append(dict(office_id=1,resource_code='electricity',period='2026-01',is_anomaly=False,event_id=1,excess_cost_rub=-5))
        p=baseline_predictions(t,'always_normal'); p[1]['predicted_anomaly']=True; p[3]['predicted_anomaly']=True
        events=[dict(event_id=1,anomaly_type='example',severity='weak'),dict(event_id=2,anomaly_type='example',severity='weak')]
        result=event_metrics(join_predictions(t,p),events)
        self.assertEqual(result['event_recall'],1)
        self.assertEqual(result['mean_detection_delay_months'],1)
        self.assertEqual(result['net_positive_event_cost'],25)
        self.assertEqual(result['events_without_positive_effect'],1)

    def test_resource_threshold_and_confirmation(self):
        from ml.evaluation_full import _apply
        p=baseline_predictions(self.truth,'random_ranking')
        for x in p: x.update(anomaly_score=.8, direction_positive=True)
        stats=[dict(x) for x in p]; forest=[dict(x) for x in p]
        forest[0]['direction_positive']=False
        predictions={'statistical':stats,'if_directional':forest}
        calibration={m:{'balanced':{'threshold':.7}} for m in predictions}
        resources={m:{'heat':{'balanced':{'threshold':.9}}} for m in predictions}
        selected=_apply(predictions,calibration,'balanced')
        self.assertFalse(selected['confirmation'][0]['predicted_anomaly'])
        self.assertTrue(selected['confirmation'][1]['predicted_anomaly'])
        selected=_apply(predictions,calibration,'balanced',resources)
        self.assertFalse(any(x['predicted_anomaly'] for x in selected['confirmation']))

    def test_group_split(self):
        from ml.evaluation_grouped import split_offices, temporal_split
        first=split_offices(list(range(30)))
        self.assertEqual(first,split_offices(list(reversed(range(30)))))
        self.assertFalse(first['train'] & first['test'])
        self.assertFalse(first['train'] & first['validation'])
        self.assertFalse(first['test'] & first['validation'])
        self.assertEqual(sum(map(len,first.values())),30)
        periods=[f'{year}-{month:02}' for year in (2023,2024,2025) for month in range(1,13)]
        temporal=temporal_split(periods)
        self.assertEqual([len(temporal[x]) for x in ('train','validation','test')],[24,6,6])
        self.assertFalse(temporal['train'] & temporal['test'])
