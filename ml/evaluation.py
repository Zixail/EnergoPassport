"""Small, label-independent prediction contract and evaluation primitives.

Undefined ratios and ranking metrics are represented by None, never NaN.
"""
import hashlib
import math
from collections import defaultdict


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


MODES = {'conservative':.001, 'balanced':.005, 'sensitive':.01}


def calibrate_thresholds(pairs, *, split, directional=False):
    """Choose thresholds on validation only, scanning all distinct finite scores."""
    if split != 'validation': raise ValueError('threshold calibration requires validation')
    ordered = []
    positives = sum(bool(t['is_anomaly']) for t, _ in pairs)
    negatives = len(pairs) - positives
    total_cost = sum(max(0, t.get('excess_cost_rub',0)) for t, _ in pairs if t['is_anomaly'])
    for t,p in pairs:
        if not p or p.get('anomaly_score') is None: continue
        if directional and p.get('direction_positive') is not True: continue
        if not directional and not p.get('prediction_available'): continue
        score=p['anomaly_score']
        if not math.isfinite(score): raise ValueError('non-finite score')
        ordered.append((score,bool(t['is_anomaly']),max(0,t.get('excess_cost_rub',0)) if t['is_anomaly'] else 0))
    ordered.sort(key=lambda x:x[0],reverse=True)
    # None explicitly means no alerts; avoids Infinity in serialized reports.
    candidates=[{'threshold':None,'tp':0,'fp':0,'fpr':0.0 if negatives else None,
                 'recall':0.0 if positives else None,'f0_5':0.0 if positives else None,'economic_recall':0.0 if total_cost else None}]
    tp=fp=0; cost=0.0; i=0
    while i<len(ordered):
        j=i; score=ordered[i][0]
        while j<len(ordered) and ordered[j][0]==score:
            _,y,c=ordered[j]; tp+=y; fp+=not y; cost+=c; j+=1
        candidates.append({'threshold':score,'tp':tp,'fp':fp,'fpr':_ratio(fp,negatives),
             'recall':_ratio(tp,positives),'f0_5':_ratio(1.25*tp,1.25*tp+.25*(positives-tp)+fp),
             'economic_recall':_ratio(cost,total_cost)})
        i=j
    chosen={}
    for mode,limit in MODES.items():
        valid=[x for x in candidates if x['fpr'] is not None and x['fpr']<=limit]
        def rank(x):
            primary=x['economic_recall'] if mode=='conservative' else x['f0_5'] if mode=='balanced' else x['recall']
            return (primary if primary is not None else -1, x['economic_recall'] if x['economic_recall'] is not None else -1,
                    -(x['fpr'] if x['fpr'] is not None else 1), x['threshold'] if x['threshold'] is not None else math.inf)
        best=max(valid,key=rank) if valid else None
        chosen[mode]=dict(best, fpr_limit=limit, no_alerts=best['tp']+best['fp']==0) if best else None
    return chosen


def apply_threshold(predictions, threshold, *, directional=False):
    result=[]
    for p in predictions:
        q=dict(p); score=q.get('anomaly_score'); direction=q.get('direction_positive')
        raw=score is not None and threshold is not None and score>=threshold
        if directional:
            uncertain=raw and direction is None
            q['prediction_available']=score is not None and not uncertain
            q['predicted_anomaly']=bool(raw and direction is True)
            q['status']='direction_unknown' if uncertain else 'anomaly' if q['predicted_anomaly'] else 'normal' if score is not None else 'insufficient_data'
        else:
            q['predicted_anomaly']=bool(q.get('prediction_available') and raw)
            q['status']='anomaly' if q['predicted_anomaly'] else 'normal' if q.get('prediction_available') else 'insufficient_data'
        result.append(q)
    return result


def rank_at_k(pairs, ks=(10,25,50,100)):
    ranked=[(t,p) for t,p in pairs if p and p.get('prediction_available') and p.get('anomaly_score') is not None]
    ranked.sort(key=lambda x:(-x[1]['anomaly_score'],str(x[0]['office_id']),x[0]['resource_code'],x[0]['period']))
    positives=sum(t['is_anomaly'] for t,_ in pairs)
    total=sum(max(0,t.get('excess_cost_rub',0)) for t,_ in pairs if t['is_anomaly'])
    out={}
    for k in ks:
        selected=ranked[:k]; tp=sum(t['is_anomaly'] for t,_ in selected)
        cost=sum(max(0,t.get('excess_cost_rub',0)) for t,_ in selected if t['is_anomaly'])
        out[str(k)]={'selected':len(selected),'precision':_ratio(tp,len(selected)), 'recall':_ratio(tp,positives),
                     'economic_recall':_ratio(cost,total)}
    return out


def event_metrics(pairs, events):
    groups=defaultdict(list)
    for t,p in pairs:
        if t.get('event_id') is not None: groups[t['event_id']].append((t,p))
    eligible=detected=covered=0; no_effect=0; delays=[]; net_total=net_detected=0.0
    details={}
    for event in events:
        group=groups[event['event_id']]; positive=[(t,p) for t,p in group if t['is_anomaly']]
        if not positive:
            no_effect+=1; continue
        eligible+=1
        hits=[t for t,p in positive if p and p.get('prediction_available') and p.get('predicted_anomaly')]
        coverage=any(p and p.get('prediction_available') for _,p in positive)
        covered+=coverage; detected+=bool(hits)
        net=max(0.0,sum(t.get('excess_cost_rub',0) for t,_ in group)); net_total+=net
        if hits:
            net_detected+=net
            first=min(t['period'] for t,_ in positive); hit=min(t['period'] for t in hits)
            fy,fm=map(int,first.split('-')); hy,hm=map(int,hit.split('-'))
            delays.append((hy-fy)*12+hm-fm)
        details[event['event_id']]={'detected':bool(hits),'covered':coverage,'type':event['anomaly_type'],'severity':event['severity']}
    return {'event_count':len(events),'eligible_events':eligible,'events_without_positive_effect':no_effect,
            'detected_events':detected,'event_recall':_ratio(detected,eligible), 'event_coverage':_ratio(covered,eligible),
            'mean_detection_delay_months':_ratio(sum(delays),len(delays)), 'detection_delays_months':delays,
            'net_positive_event_cost':net_total,'detected_net_positive_event_cost':net_detected,
            'event_economic_recall':_ratio(net_detected,net_total),'details':details}
