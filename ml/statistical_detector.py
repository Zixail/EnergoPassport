"""Explainable, causal monthly anomaly detector over feature-engineering output."""
from collections import defaultdict
import calendar
import math
import statistics

from ml.periods import month_number

DEFAULT_CONFIG = {'min_history': 3, 'min_peers': 2, 'robust_z_threshold': 3.5,
                  'relative_threshold': .5, 'minimum_relative_deviation': .15,
                  'suspicious_score': .4, 'anomaly_score': .7}
UNITS = {'electricity': 'кВт·ч', 'heat': 'Гкал', 'cold_water': 'м³', 'hot_water': 'м³', 'gas': 'м³'}


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def _channel(observed, expected, cfg, *, mad=None, **details):
    if not _number(observed) or not _number(expected) or expected < 0:
        return None
    delta = observed - expected
    # A zero baseline supplies an expected value, but no dimensionless score.
    relative = delta / expected if expected > 0 else None
    z = delta / (1.4826 * mad) if _number(mad) and mad > 0 else None
    score = None if relative is None else min(1.0, max(0.0, relative) / cfg['relative_threshold'] * .5)
    if relative is not None and relative >= cfg['minimum_relative_deviation'] and z is not None:
        score = max(score, min(1.0, max(0.0, z) / cfg['robust_z_threshold'] * .5))
    return {'observed': observed, 'expected': expected, 'relative_deviation': relative,
            'robust_z': z, 'mad': mad, 'score': score, **details}


def detect_statistical_anomalies(feature_result, *, config=None):
    """Return one prediction per feature row or keyed quarantined observation.

    Only feature rows and optional gas_heating_confirmed metadata are read; truth
    and arbitrary additional fields are ignored. Input order does not affect output.
    """
    if not isinstance(feature_result, dict) or not isinstance(feature_result.get('rows'), list):
        raise ValueError('feature_result must contain rows')
    cfg = dict(DEFAULT_CONFIG)
    if config is not None:
        if not isinstance(config, dict) or set(config) - set(cfg):
            raise ValueError('unknown detector configuration')
        cfg.update(config)
    if any(type(cfg[x]) is not int or cfg[x] < 1 for x in ('min_history', 'min_peers')):
        raise ValueError('minimum counts must be positive integers')
    for name in ('robust_z_threshold', 'relative_threshold', 'minimum_relative_deviation', 'suspicious_score', 'anomaly_score'):
        if not _number(cfg[name]) or cfg[name] <= 0:
            raise ValueError('thresholds must be positive finite numbers')
    if not cfg['suspicious_score'] < cfg['anomaly_score'] <= 1:
        raise ValueError('invalid score thresholds')
    groups = defaultdict(list)
    seen = set()
    for row in feature_result['rows']:
        key = (row['office_id'], row['resource_code'], row['period'])
        if key in seen or month_number(key[2]) is None:
            raise ValueError('duplicate or invalid observation key')
        seen.add(key)
        groups[key[:2]].append(row)
    output = []
    for (oid, resource), series in groups.items():
        series.sort(key=lambda row: row['period'])
        previous = {}
        for row in series:
            period = row['period']; number = month_number(period)
            f = row.get('features') or {}; meta = row.get('metadata') or {}
            value = f.get('consumption'); evidence = {}
            valid = _number(value) and value >= 0 and meta.get('completeness') in ('complete', 'assumed_single_meter')
            if valid:
                days = f.get('calendar_days'); hdd = f.get('heating_degree_days'); area = f.get('area_m2')
                gas_heat = resource == 'gas' and meta.get('gas_heating_confirmed') is True
                elec_heat = resource == 'electricity' and meta.get('electric_heating_confirmed') is True
                climate_resource = resource == 'heat' or gas_heat or elec_heat
                if resource in ('electricity', 'cold_water', 'hot_water') and not elec_heat:
                    history = [previous[n]['features']['consumption'] for n in range(number-6, number) if n in previous]
                    if len(history) >= cfg['min_history']:
                        median = statistics.median(history)
                        mad = statistics.median(abs(x-median) for x in history)
                        evidence['historical'] = _channel(value, median, cfg, mad=mad, history_count=len(history))
                prior = previous.get(number-12)
                if prior:
                    old = prior['features']; old_value = old.get('consumption')
                    expected = None
                    if climate_resource:
                        old_hdd = old.get('heating_degree_days')
                        if _number(hdd) and hdd > 0 and _number(old_hdd) and old_hdd > 0 and _number(old_value):
                            expected = old_value * hdd / old_hdd
                    elif resource in ('electricity', 'cold_water', 'hot_water'):
                        old_days = old.get('calendar_days')
                        if _number(days) and days > 0 and _number(old_days) and old_days > 0 and _number(old_value):
                            expected = old_value * days / old_days
                    if expected is not None:
                        evidence['seasonal'] = _channel(value, expected, cfg, reference_period=prior['period'])
                if climate_resource and _number(hdd) and (hdd >= 240 if elec_heat else hdd > 0) and _number(area) and area > 0:
                    ratios = []
                    for n in range(number-24, number):
                        old = previous.get(n)
                        if old:
                            of = old['features']; oh = of.get('heating_degree_days'); oa = of.get('area_m2'); ov = of.get('consumption')
                            if _number(oh) and (oh >= 240 if elec_heat else oh > 0) and _number(oa) and oa > 0 and _number(ov):
                                ratios.append(ov / (oh * oa))
                    if len(ratios) >= cfg['min_history']:
                        mid = statistics.median(ratios); mad = statistics.median(abs(x-mid) for x in ratios)
                        evidence['climate'] = _channel(value, mid*hdd*area, cfg, mad=mad*hdd*area, history_count=len(ratios), hdd=hdd)
                if resource in ('electricity', 'heat', 'cold_water', 'hot_water'):
                    peers = f.get('peer_count'); center = f.get('peer_median_per_m2'); pmad = f.get('peer_mad_per_m2')
                    if _number(peers) and peers >= cfg['min_peers'] and _number(center) and _number(area) and area > 0:
                        evidence['peer'] = _channel(value, center*area, cfg, mad=pmad*area if _number(pmad) else None, peer_count=peers)
                if resource == 'electricity':
                    nominal = f.get('equipment_nominal_kwh')
                    if _number(nominal) and nominal > 0:
                        evidence['engineering'] = _channel(value, nominal, cfg, registry_completeness='unconfirmed')
                previous[number] = row
            evidence = {k:v for k,v in evidence.items() if v is not None}
            # Engineering is descriptive only, never creates an alert or expected value.
            usable = [v for k,v in evidence.items() if k != 'engineering' and v['score'] is not None]
            expected_values = [v['expected'] for k,v in evidence.items() if k != 'engineering']
            expected = statistics.median(expected_values) if expected_values else None
            score = max((v['score'] for v in usable), default=None)
            status = ('insufficient_data' if score is None else 'anomaly' if score >= cfg['anomaly_score'] else
                      'suspicious' if score >= cfg['suspicious_score'] else 'normal')
            explanation = None
            if status in ('suspicious', 'anomaly'):
                best = max((k for k in evidence if k != 'engineering' and evidence[k]['score'] is not None), key=lambda k:evidence[k]['score'])
                ev = evidence[best]
                explanation = (f"Потребление {resource}: {value:.2f} {UNITS.get(resource, 'ед.')}; "
                    f"{best}: ожидается {ev['expected']:.2f}, отклонение {ev['relative_deviation']*100:.1f}%. "
                    'Статистическое отклонение не устанавливает причину.')
            output.append({'office_id':oid, 'resource_code':resource, 'period':period, 'model_name':'statistical_detector',
                'model_version':'1', 'anomaly_score':score, 'status':status, 'predicted_anomaly':status == 'anomaly',
                'prediction_available':score is not None, 'expected_consumption':expected,
                'estimated_excess_consumption':max(0, value-expected) if valid and expected is not None else None,
                'explanation':explanation, 'evidence':evidence})
    for item in feature_result.get('excluded', []):
        if item.get('reason') != 'no_usable_readings':
            continue
        k = (item.get('office_id'), item.get('resource_code'), item.get('period'))
        if k in seen:
            raise ValueError('duplicate excluded observation')
        seen.add(k)
        output.append({'office_id':k[0], 'resource_code':k[1], 'period':k[2], 'model_name':'statistical_detector',
            'model_version':'1', 'anomaly_score':None, 'status':'insufficient_data', 'predicted_anomaly':False,
            'prediction_available':False, 'expected_consumption':None, 'estimated_excess_consumption':None,
            'explanation':None, 'evidence':{}})
    return sorted(output, key=lambda r:(type(r['office_id']).__name__, str(r['office_id']), r['resource_code'], r['period']))
