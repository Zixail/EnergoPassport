"""Resource-specific Isolation Forest trained independently of inference."""
from collections import defaultdict
import math
import pickle
import statistics
import time

import sklearn
from sklearn.ensemble import IsolationForest

COMMON = ('consumption_per_m2', 'consumption_per_calendar_day', 'historical_median_relative_deviation',
          'robust_z', 'peer_relative_deviation', 'month_sin', 'month_cos')
FEATURES = {
    'electricity': COMMON + ('consumption_per_operating_hour', 'consumption_to_nominal', 'cooling_degree_days'),
    'heat': ('heat_kwh_per_m2', 'heat_kwh_per_m2_hdd', 'heating_degree_days', 'outdoor_temperature_c',
             'historical_median_relative_deviation', 'robust_z', 'peer_relative_deviation', 'month_sin', 'month_cos'),
    'cold_water': COMMON + ('water_liters_per_staff', 'water_liters_per_visitor'),
    'hot_water': COMMON + ('water_liters_per_staff', 'water_liters_per_visitor', 'hot_water_fraction'),
    'gas': COMMON + ('heating_degree_days', 'outdoor_temperature_c'),
}
DEFAULT_CONFIG = {'n_estimators':150, 'max_samples':512, 'contamination':'auto', 'max_features':1.0,
                  'bootstrap':False, 'random_state':42, 'n_jobs':1, 'min_train_samples':100}


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def _valid(row):
    f = row.get('features') or {}
    v = f.get('consumption')
    return _number(v) and v >= 0 and (row.get('metadata') or {}).get('completeness') in ('complete', 'assumed_single_meter')


def _rows(result):
    if not isinstance(result, dict) or not isinstance(result.get('rows'), list):
        raise ValueError('feature_result must contain rows')
    seen = set()
    for row in result['rows']:
        key = (row['office_id'], row['resource_code'], row['period'])
        if key in seen: raise ValueError('duplicate observation key')
        seen.add(key)
        yield row


def fit_isolation_forest(feature_result, *, config=None):
    """Fit only from the supplied training features; truth is never examined."""
    cfg = dict(DEFAULT_CONFIG)
    if config is not None:
        if not isinstance(config, dict) or set(config) - set(cfg): raise ValueError('unknown configuration')
        cfg.update(config)
    if type(cfg['min_train_samples']) is not int or cfg['min_train_samples'] < 2:
        raise ValueError('min_train_samples must be at least two')
    grouped = defaultdict(list)
    for row in _rows(feature_result):
        if _valid(row) and row['resource_code'] in FEATURES:
            grouped[row['resource_code']].append(row)
    models = {}; training = {}
    for resource, names in FEATURES.items():
        rows = sorted(grouped[resource], key=lambda r:(str(r['office_id']), r['period']))
        start = time.perf_counter()
        if len(rows) < cfg['min_train_samples']:
            training[resource] = {'observations':len(rows), 'reason':'insufficient_train', 'seconds':time.perf_counter()-start}
            continue
        values = {name:[r['features'].get(name) for r in rows if _number(r['features'].get(name))] for name in names}
        features = [name for name in names if values[name]]
        if not features:
            training[resource] = {'observations':len(rows), 'reason':'no_available_features', 'seconds':time.perf_counter()-start}
            continue
        medians = {name:statistics.median(values[name]) for name in features}
        matrix = [[r['features'][name] if _number(r['features'].get(name)) else medians[name] for name in features] for r in rows]
        kwargs = {k:v for k,v in cfg.items() if k != 'min_train_samples'}
        if type(kwargs['max_samples']) is int: kwargs['max_samples'] = min(kwargs['max_samples'],len(rows))
        model = IsolationForest(**kwargs).fit(matrix)
        models[resource] = {'estimator':model, 'features':features, 'medians':medians, 'threshold':float(-model.offset_)}
        training[resource] = {'observations':len(rows), 'seconds':time.perf_counter()-start,
                              'excluded_features':[name for name in names if name not in features]}
    return {'format_version':1, 'model_version':'1', 'sklearn_version':sklearn.__version__, 'models':models,
            'config':cfg, 'training':training}


def predict_isolation_forest(model_bundle, feature_result, *, config=None):
    """Inference only. Directional mode treats absent direction as unknown for raw alerts."""
    cfg = {'mode':'raw', 'thresholds':{}}
    if config is not None:
        if not isinstance(config, dict) or set(config)-set(cfg): raise ValueError('unknown prediction configuration')
        cfg.update(config)
    if cfg['mode'] not in ('raw','directional') or not isinstance(cfg['thresholds'],dict):
        raise ValueError('invalid prediction configuration')
    if any(k not in FEATURES or not _number(v) for k,v in cfg['thresholds'].items()):
        raise ValueError('invalid resource threshold')
    grouped = defaultdict(list); output = []; seen = set()
    for row in _rows(feature_result):
        key = (row['office_id'],row['resource_code'],row['period']); seen.add(key)
        grouped[row['resource_code']].append(row)
    for resource, rows in grouped.items():
        model = model_bundle['models'].get(resource)
        eligible = [r for r in rows if _valid(r) and model is not None]
        scores = {}
        if eligible:
            names = model['features']; medians = model['medians']
            matrix = [[r['features'][n] if _number(r['features'].get(n)) else medians[n] for n in names] for r in eligible]
            raw_scores = -model['estimator'].score_samples(matrix)
            scores = {id(row):float(score) for row,score in zip(eligible,raw_scores)}
        for row in rows:
            f = row.get('features') or {}; score = scores.get(id(row)); direction = None
            # Positive history or peer deviation supports upward direction. A negative
            # result requires all available evidence to be non-positive.
            is_elec_heat = (
                resource == 'electricity'
                and (row.get('metadata') or {}).get('electric_heating_confirmed') is True
                and _number(f.get('heating_degree_days'))
                and f.get('heating_degree_days') >= 240
            )
            if is_elec_heat:
                eh_ev = []
                if _number(f.get('peer_relative_deviation')):
                    eh_ev.append(f.get('peer_relative_deviation') > 0)
                if _number(f.get('change_12')):
                    eh_ev.append(f.get('change_12') > 0.15)
                if eh_ev:
                    direction = any(eh_ev)
            else:
                evidence = [f.get(k) for k in ('historical_median_relative_deviation','peer_relative_deviation') if _number(f.get(k))]
                if evidence: direction = any(x > 0 for x in evidence)
            raw = score is not None and score > cfg['thresholds'].get(resource, model['threshold'])
            uncertain = cfg['mode'] == 'directional' and raw and direction is None
            alert = bool(raw and (cfg['mode'] == 'raw' or direction is True))
            available = score is not None and not uncertain
            status = 'insufficient_data' if score is None else 'direction_unknown' if uncertain else 'anomaly' if alert else 'normal'
            explanation = None
            if alert:
                explanation = (f"Isolation Forest: нетипичное потребление {f['consumption']:.2f}, score {score:.4f}; "
                    f"историческое отклонение {f.get('historical_median_relative_deviation')}, "
                    f"отклонение от peer {f.get('peer_relative_deviation')}, HDD {f.get('heating_degree_days')}. "
                    'Контекст не доказывает причину или вклад признаков.')
            output.append({'office_id':row['office_id'], 'resource_code':resource, 'period':row['period'],
                'model_name':'isolation_forest_'+cfg['mode'], 'model_version':model_bundle['model_version'],
                'anomaly_score':score, 'predicted_anomaly':alert, 'prediction_available':available,
                'status':status, 'direction_positive':direction, 'raw_anomaly':bool(raw),
                'explanation':explanation, 'expected_consumption':None, 'estimated_excess_consumption':None,
                'available_features':[n for n in model['features'] if _number(f.get(n))] if model and score is not None else []})
    for item in feature_result.get('excluded', []):
        if item.get('reason') != 'no_usable_readings': continue
        key = (item['office_id'],item['resource_code'],item['period'])
        if key in seen: raise ValueError('duplicate excluded observation')
        seen.add(key)
        output.append({'office_id':key[0], 'resource_code':key[1], 'period':key[2], 'model_name':'isolation_forest_'+cfg['mode'],
            'model_version':model_bundle['model_version'], 'anomaly_score':None, 'predicted_anomaly':False,
            'prediction_available':False, 'status':'insufficient_data', 'direction_positive':None, 'raw_anomaly':False,
            'explanation':None, 'expected_consumption':None, 'estimated_excess_consumption':None, 'available_features':[]})
    return sorted(output,key=lambda r:(type(r['office_id']).__name__,str(r['office_id']),r['resource_code'],r['period']))


def save_model_bundle(model_bundle, path):
    """Save a local bundle; refuse overwriting an existing artifact."""
    with open(path, 'xb') as f: pickle.dump(model_bundle, f, protocol=pickle.HIGHEST_PROTOCOL)


def load_model_bundle(path):
    """Load trusted local pickle only: unpickling may execute arbitrary code."""
    with open(path, 'rb') as f: bundle = pickle.load(f)
    if bundle.get('format_version') != 1 or bundle.get('sklearn_version') != sklearn.__version__:
        raise ValueError('unsupported bundle or scikit-learn version')
    return bundle
