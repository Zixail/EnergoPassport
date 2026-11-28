"""Read-only orchestration for the existing ML components."""
from __future__ import annotations

import json
from ml.data_quality import validate_dataset
from ml.feature_engineering import build_features
from ml.statistical_detector import detect_statistical_anomalies
from ml.economic_data import prepare_economic_data, annual_baseline
from ml.recommendation_engine import generate_recommendations
from ml.passport_benchmark import analyze_network

_SECTIONS = ('regions', 'resource_types', 'post_offices', 'office_equipment',
             'meters', 'meter_readings', 'tariffs', 'periods')


def _json_checked(value):
    # Reject invalid output rather than silently turn non-finite values into data.
    json.dumps(value, allow_nan=False, ensure_ascii=False)
    return value


def analyze_dataset(dataset, *, config=None, isolation_forest_bundle=None):
    """Analyze one unchanged dataset; no training or fabricated fallback is used."""
    if not isinstance(dataset, dict):
        raise TypeError('dataset must be a dictionary')
    if any(k in dataset and dataset[k] is not None and not isinstance(dataset[k], list)
           for k in _SECTIONS):
        raise ValueError('dataset sections must be lists or null')
    if config is None:
        config = {}
    if not isinstance(config, dict) or set(config) - {'recommendations', 'isolation_forest', 'feature_engineering'}:
        raise ValueError('invalid pipeline configuration')
    forest_config = config.get('isolation_forest', {})
    if (not isinstance(forest_config, dict) or set(forest_config) - {'mode'}
            or forest_config.get('mode', 'raw') not in ('raw', 'directional')):
        raise ValueError('invalid isolation forest configuration')
    forest_mode = forest_config.get('mode', 'raw')
    recommendation_config = config.get('recommendations')
    if recommendation_config is not None and not isinstance(recommendation_config, dict):
        raise ValueError('recommendations configuration must be a dictionary')
    feature_config = config.get('feature_engineering')
    if feature_config is not None and not isinstance(feature_config, dict):
        raise ValueError('feature_engineering configuration must be a dictionary')

    result = {
        'schema_version': '1.0', 'status': 'partial', 'data_quality': None,
        'feature_summary': None, 'office_ratings': [], 'twin_benchmarks': {},
        'network_summary': {}, 'statistical_predictions': [],
        'isolation_forest_predictions': [], 'recommendations': [],
        'economic_summary': None, 'module_status': {}, 'warnings': [],
        'limitations': [
            'Detector outputs are deviations requiring review, not confirmed faults.',
            'Recommendations are scenarios requiring verification; overlapping effects are not summed.',
            'Isolation Forest scores are not probabilities of failure.',
        ],
    }
    statuses = result['module_status']

    def run(name, func):
        try:
            value = func()
            statuses[name] = {'status': 'ok'}
            return value
        except Exception as exc:
            # Exception text may contain a dataset value or PII; expose only its type.
            statuses[name] = {'status': 'error', 'reason': type(exc).__name__}
            return None

    quality = run('data_quality', lambda: _json_checked(
        validate_dataset(dataset, config={'deduplicate_identical': True})))
    if quality is not None:
        result['data_quality'] = quality
    features = None
    if quality is None:
        statuses['feature_engineering'] = {'status': 'skipped', 'reason': 'data_quality unavailable'}
    else:
        features = run('feature_engineering', lambda: build_features(dataset, config=feature_config, quality_report=quality))
        if features is not None:
            try:
                result['feature_summary'] = _json_checked(features['summary'])
                if not features['rows']:
                    statuses['feature_engineering'] = {'status': 'insufficient_data', 'reason': 'no usable observations'}
            except Exception as exc:
                features = None
                statuses['feature_engineering'] = {'status': 'error', 'reason': type(exc).__name__}

    benchmark = run('passport_benchmark', lambda: _json_checked(analyze_network(
        dataset.get('post_offices') or [], dataset.get('office_equipment'),
        dataset.get('meter_readings'), dataset.get('tariffs'),
        strict_data=True, enable_legacy_isolation_forest=False)))
    if benchmark is not None:
        meta = benchmark.get('metadata', {})
        if meta.get('status') == 'unavailable':
            statuses['passport_benchmark'] = {
                'status': 'unavailable', 'reason': 'Strict benchmark is not implemented.'}
        else:
            statuses['passport_benchmark'] = {'status': 'error', 'reason': 'Unexpected strict benchmark response'}

    stats = None
    if features is None:
        statuses['statistical_detector'] = {'status': 'skipped', 'reason': 'features unavailable'}
    elif not features['rows'] and not features['excluded']:
        statuses['statistical_detector'] = {'status': 'insufficient_data', 'reason': 'no observations'}
    else:
        stats = run('statistical_detector', lambda: _json_checked(detect_statistical_anomalies(features)))
        if stats is not None:
            result['statistical_predictions'] = stats

    forest = None
    if isolation_forest_bundle is None:
        statuses['isolation_forest'] = {'status': 'unavailable', 'reason': 'no trained bundle supplied',
                                        'configuration': {'mode': forest_mode, 'thresholds': 'bundle'}}
    elif features is None:
        statuses['isolation_forest'] = {'status': 'skipped', 'reason': 'features unavailable'}
    else:
        def predict():
            import sklearn
            from ml.isolation_forest_detector import predict_isolation_forest
            bundle = isolation_forest_bundle
            if (not isinstance(bundle, dict) or bundle.get('format_version') != 1
                    or bundle.get('sklearn_version') != sklearn.__version__
                    or not isinstance(bundle.get('models'), dict) or not bundle['models']
                    or not bundle.get('model_version')):
                raise ValueError('incompatible model bundle')
            return _json_checked(predict_isolation_forest(bundle, features, config={'mode': forest_mode}))
        forest = run('isolation_forest', predict)
        statuses['isolation_forest']['configuration'] = {'mode': forest_mode, 'thresholds': 'bundle'}
        if forest is not None:
            result['isolation_forest_predictions'] = forest
            if not any(p.get('prediction_available') for p in forest):
                statuses['isolation_forest']['status'] = 'insufficient_data'
                statuses['isolation_forest']['reason'] = 'no available predictions'

    economic = None
    if features is None or quality is None:
        statuses['economic_data'] = {'status': 'skipped', 'reason': 'features or data quality unavailable'}
    else:
        economic = run('economic_data', lambda: prepare_economic_data(
            dataset, quality_report=quality, feature_result=features))
        if economic is not None:
            def baselines():
                keys = set((r['office_id'], r['resource_code']) for r in features['rows'])
                keys.update((r['office_id'], r['resource_code']) for r in features['excluded']
                            if r.get('reason') == 'no_usable_readings')
                end = (recommendation_config or {}).get('as_of_period') or economic['last_period']
                if not end:
                    return []
                return _json_checked([annual_baseline(economic, office, resource, as_of_period=end)
                    for office, resource in sorted(keys, key=lambda k: (type(k[0]).__name__, str(k[0]), k[1]))])
            bases = run('economic_summary', baselines)
            if bases is not None:
                result['economic_summary'] = {'baselines': bases}
                if not bases:
                    statuses['economic_summary'] = {'status': 'insufficient_data', 'reason': 'no baseline period or observations'}
        else:
            statuses['economic_summary'] = {'status': 'skipped', 'reason': 'economic context unavailable'}
    if 'economic_summary' not in statuses:
        statuses['economic_summary'] = {'status': 'skipped', 'reason': 'economic context unavailable'}

    if features is None or economic is None or stats is None:
        statuses['recommendations'] = {'status': 'skipped', 'reason': 'required inputs unavailable'}
    else:
        recommendations = run('recommendations', lambda: _json_checked(generate_recommendations(
            dataset, feature_result=features, economic_context=economic,
            statistical_predictions=stats, if_predictions=forest or [], config=recommendation_config)))
        if recommendations is not None:
            result['recommendations'] = recommendations

    if quality is not None and quality['summary'].get('issues_by_severity', {}).get('ERROR', 0):
        result['warnings'].append('Data Quality reports errors; affected records require review.')
    required = ('data_quality', 'feature_engineering', 'passport_benchmark',
                'statistical_detector', 'economic_data', 'economic_summary', 'recommendations')
    if all(statuses[k]['status'] == 'ok' for k in required):
        result['status'] = 'ok'
    elif quality is None:
        result['status'] = 'error'
    elif not (dataset.get('post_offices') or dataset.get('meter_readings')):
        result['status'] = 'insufficient_data'
    return _json_checked(result)
