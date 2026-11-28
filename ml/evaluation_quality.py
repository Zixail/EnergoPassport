"""Q01–Q12 robustness check on a separate synthetic realization."""
import time

from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.feature_engineering import build_features
from ml.evaluation import key, join_predictions, metrics
from ml.evaluation_full import _scores, _apply


def run_quality(bundle,calibration):
    start=time.perf_counter()
    dataset,truth=generate_research_dataset(901,office_count=100,months=24,end_period='2026-11',
        anomaly_seed=1901,anomaly_office_fraction=.15)
    damaged,corruptions=corrupt_dataset(dataset,corruption_seed=42)
    original_features=build_features(dataset); damaged_features=build_features(damaged)
    original=_apply(_scores(original_features,bundle,dataset),calibration,'balanced')
    broken=_apply(_scores(damaged_features,bundle,damaged),calibration,'balanced')
    # A changed, removed, or quarantined reading is not paired with old energy truth.
    damaged_keys={(x['office_id'],x['resource_code'],x['period']) for x in corruptions}
    old={key(r):r['features'].get('consumption') for r in original_features['rows']}
    new={key(r):r['features'].get('consumption') for r in damaged_features['rows']}
    trusted={k for k in old.keys() & new.keys() if k not in damaged_keys and old[k] is not None and old[k]==new[k]}
    labels=[t for t in truth['observations'] if key(t) in trusted]
    result={'config':{'offices':100,'months':24,'seed':901,'anomaly_seed':1901,'fraction':.15,'corruption_seed':42},
        'corruption_scenarios':[x['scenario'] for x in corruptions], 'modified_original_keys':len(damaged_keys),
        'trustworthy_matched_observations':len(labels),'excluded_from_energy_comparison':len(truth['observations'])-len(labels),
        'trustworthy_positive_observations':sum(t['is_anomaly'] for t in labels),
        'original_quality':original_features['summary']['quality_summary'], 'damaged_quality':damaged_features['summary']['quality_summary'],
        'models':{}}
    for model in original:
        origidx={key(p):p for p in original[model]}; badidx={key(p):p for p in broken[model]}
        a=join_predictions(labels,[origidx[k] for k in trusted if k in origidx]); b=join_predictions(labels,[badidx[k] for k in trusted if k in badidx])
        result['models'][model]={'original_trustworthy':metrics(a),'damaged_trustworthy':metrics(b),
            'original_available_all_truth':sum(bool(origidx.get(key(t),{}).get('prediction_available')) for t in truth['observations']),
            'damaged_available_all_truth':sum(bool(badidx.get(key(t),{}).get('prediction_available')) for t in truth['observations'])}
    result['seconds']=time.perf_counter()-start
    result['note']='Only unchanged complete observations are used for energy metrics; damaged and missing consumption is not compared with old truth.'
    return result
