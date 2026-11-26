"""Small, label-independent prediction contract and evaluation primitives.

Undefined ratios and ranking metrics are represented by None, never NaN.
"""
import hashlib
import math


def key(row):
    return (row['office_id'], row['resource_code'], row['period'])


def baseline_predictions(rows, name, seed=2026):
    if name not in ('always_normal', 'random_ranking'):
        raise ValueError('Unavailable model: ' + name)
    result = []
    for row in rows:
        k = key(row)
        score = None
        if name == 'random_ranking':
            value = hashlib.sha256(repr((seed, k)).encode('utf-8')).digest()
            score = int.from_bytes(value[:8], 'big') / 2**64
        result.append(dict(zip(('office_id', 'resource_code', 'period'), k),
                           model_name=name, model_version='1', anomaly_score=score,
                           predicted_anomaly=False, status='normal',
                           prediction_available=True, expected_consumption=None,
                           estimated_excess_consumption=None, explanation=None))
    return result


def join_predictions(truth, predictions):
    indexed = {}
    for p in predictions:
        k = key(p)
        if k in indexed:
            raise ValueError('duplicate prediction key')
        indexed[k] = p
    seen = set()
    result = []
    for t in truth:
        k = key(t)
        if k in seen:
            raise ValueError('duplicate truth key')
        seen.add(k)
        result.append((t, indexed.get(k)))
    if set(indexed) - seen:
        raise ValueError('prediction without truth')
    return result


def _ratio(a, b):
    return a / b if b else None


def metrics(pairs):
    tp = fp = tn = fn = available = insufficient = excluded_positive = 0
    positive_cost = detected_cost = 0.0
    ranked = []
    for t, p in pairs:
        y = bool(t['is_anomaly'])
        usable = p is not None and bool(p.get('prediction_available'))
        available += usable
        insufficient += bool(p and p.get('status') == 'insufficient_data')
        excluded_positive += y and not usable
        pred = usable and bool(p.get('predicted_anomaly'))
        tp += y and pred
        fn += y and not pred
        fp += not y and pred
        tn += not y and not pred
        cost = max(0.0, t.get('excess_cost_rub', 0.0)) if y else 0.0
        positive_cost += cost
        detected_cost += cost if pred else 0.0
        score = p.get('anomaly_score') if usable else None
        if score is not None:
            if not math.isfinite(score):
                raise ValueError('non-finite score')
            ranked.append((score, y))
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    specificity = _ratio(tn, tn + fp)
    def fscore(beta):
        denominator = (1 + beta**2) * tp + beta**2 * fn + fp
        return _ratio((1 + beta**2) * tp, denominator)
    # Rank metrics are restricted to scored observations and use grouped ties.
    ap = auc = None
    positives = sum(y for _, y in ranked)
    negatives = len(ranked) - positives
    if positives:
        ordered = sorted(ranked, reverse=True)
        seen = true = 0
        ap = 0.0
        while seen < len(ordered):
            end = seen
            group_positive = 0
            while end < len(ordered) and ordered[end][0] == ordered[seen][0]:
                group_positive += ordered[end][1]
                end += 1
            true += group_positive
            ap += group_positive / positives * true / end
            seen = end
        if negatives:
            wins = 0.0
            negatives_below = 0
            ordered = sorted(ranked)
            i = 0
            while i < len(ordered):
                j = i
                gp = gn = 0
                while j < len(ordered) and ordered[j][0] == ordered[i][0]:
                    gp += ordered[j][1]
                    gn += not ordered[j][1]
                    j += 1
                wins += gp * (negatives_below + gn / 2)
                negatives_below += gn
                i = j
            auc = wins / (positives * negatives)
    denominator = (tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)
    return {'tp':tp, 'fp':fp, 'tn':tn, 'fn':fn, 'precision':precision,
            'recall':recall, 'f1':fscore(1), 'f0_5':fscore(.5),
            'accuracy':_ratio(tp + tn, len(pairs)), 'specificity':specificity,
            'balanced_accuracy':(recall + specificity) / 2 if recall is not None and specificity is not None else None,
            'fpr':_ratio(fp, fp + tn), 'fnr':_ratio(fn, fn + tp),
            'mcc':(tp * tn - fp * fn) / math.sqrt(denominator) if denominator else None,
            'average_precision':ap, 'roc_auc':auc, 'scored_count':len(ranked),
            'coverage':_ratio(available, len(pairs)), 'insufficient_data':insufficient,
            'excluded_positive':excluded_positive, 'positive_excess_cost':positive_cost,
            'detected_positive_excess_cost':detected_cost,
            'missed_positive_excess_cost':positive_cost-detected_cost,
            'economic_recall':_ratio(detected_cost, positive_cost)}
