import json
import unittest

from ml.evaluation import baseline_predictions, join_predictions, metrics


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
