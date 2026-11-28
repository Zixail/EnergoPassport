"""Controlled synthetic disturbances with separate counterfactual ground truth."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import random
import sys
from typing import Any

from data.consumption_model import calculate_month
from data.generate_seed import generate_dataset, group_equipment_by_office

TYPES = ('unauthorized_electrical_load', 'equipment_no_sleep', 'inefficient_lighting',
         'envelope_heat_loss', 'overheating', 'inefficient_cooling', 'water_leak',
         'boiler_efficiency_degradation', 'consumption_spike')
SEVERITIES = {'weak': 0.5, 'moderate': 1.0, 'strong': 2.0, 'critical': 3.0}
DEFAULT_DISTRIBUTION = {'weak': 0.25, 'moderate': 0.35, 'strong': 0.25, 'critical': 0.15}


def _valid_types(office, equipment, allowed):
    categories = {e['category'] for e in equipment}
    return [kind for kind in allowed if
            (kind != 'equipment_no_sleep' or 'cash_desk' in categories) and
            (kind != 'inefficient_lighting' or 'lighting' in categories) and
            (kind != 'inefficient_cooling' or 'hvac' in categories) and
            (kind != 'boiler_efficiency_degradation' or office['heating_source'] == 'own_gas_boiler')]


def _parameters(kind, severity, target):
    level = SEVERITIES[severity]
    if kind == 'unauthorized_electrical_load':
        return {'extra_power_kw': 0.3 * level, 'hours_per_day': 12.0, 'night_fraction': 0.5}
    if kind == 'equipment_no_sleep':
        return {'extra_hours_per_day': min(12.0, 2.0 * level)}
    if kind == 'inefficient_lighting':
        return {'power_increase_fraction': 0.25 * level}
    if kind == 'envelope_heat_loss':
        return {'loss_increase_fraction': 0.2 * level}
    if kind == 'overheating':
        return {'temperature_increase_c': 1.0 * level}
    if kind == 'inefficient_cooling':
        return {'cooling_increase_fraction': 0.35 * level}
    if kind == 'water_leak':
        return {'leak_liters_per_hour': 2.0 * level, 'hours_per_day': 24.0, 'target_resource_code': target}
    if kind == 'boiler_efficiency_degradation':
        return {'efficiency_reduction_fraction': 0.12 * level}
    return {'increase_fraction': 0.3 * level, 'target_resource_code': target}


def _validate(anomaly_seed, fraction, allowed, distribution, duration, months):
    if type(anomaly_seed) is not int:
        raise TypeError('anomaly_seed must be an integer')
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not math.isfinite(fraction) or not 0 <= fraction <= 1:
        raise ValueError('anomaly_office_fraction must be between 0 and 1')
    if not isinstance(allowed, (tuple, list)) or not allowed or len(set(allowed)) != len(allowed) or any(k not in TYPES for k in allowed):
        raise ValueError('allowed_anomaly_types must contain distinct known types')
    if not isinstance(distribution, dict) or set(distribution) != set(SEVERITIES) or any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) or v < 0 for v in distribution.values()) or sum(distribution.values()) <= 0:
        raise ValueError('severity_distribution must have nonnegative finite weights for all severities')
    if not isinstance(duration, (tuple, list)) or len(duration) != 2 or any(type(v) is not int for v in duration) or not 1 <= duration[0] <= duration[1] or duration[0] > months:
        raise ValueError('duration_range must be positive and overlap history')


def plan_events(dataset, *, anomaly_seed=2026, anomaly_office_fraction=0.15,
                allowed_anomaly_types=TYPES, severity_distribution=None, duration_range=(1, 6)):
    distribution = DEFAULT_DISTRIBUTION if severity_distribution is None else severity_distribution
    _validate(anomaly_seed, anomaly_office_fraction, allowed_anomaly_types, distribution, duration_range, len(dataset['periods']))
    rng = random.Random(anomaly_seed)
    eq_map = group_equipment_by_office(dataset['office_equipment'])
    eligible = [(office, _valid_types(office, eq_map.get(office['id'], []), allowed_anomaly_types)) for office in dataset['post_offices']]
    eligible = [(office, kinds) for office, kinds in eligible if kinds]
    desired = round(len(dataset['post_offices']) * anomaly_office_fraction)
    if desired > len(eligible):
        raise ValueError('not enough eligible offices for requested anomaly fraction')
    selected = rng.sample(eligible, desired)
    events = []
    periods = dataset['periods']
    for office, kinds in selected:
        kind = rng.choice(kinds)
        severity = rng.choices(list(SEVERITIES), weights=[distribution[k] for k in SEVERITIES])[0]
        duration = 1 if kind == 'consumption_spike' else rng.randint(duration_range[0], min(duration_range[1], len(periods)))
        start = rng.randrange(len(periods) - duration + 1)
        heating = {'central_tso': 'heat', 'own_gas_boiler': 'gas', 'electric_heating': 'electricity'}[office['heating_source']]
        target = ('electricity' if kind in TYPES[:3] or kind == 'inefficient_cooling' else
                  heating if kind in ('envelope_heat_loss', 'overheating') else
                  'gas' if kind == 'boiler_efficiency_degradation' else
                  'cold_water' if kind == 'water_leak' else rng.choice(['electricity', 'cold_water']))
        profile = 'gradual' if duration > 1 and kind in ('envelope_heat_loss', 'water_leak', 'boiler_efficiency_degradation') and rng.random() < 0.5 else 'constant'
        events.append({'event_id': len(events) + 1, 'office_id': office['id'], 'anomaly_type': kind,
                       'target_resource_code': target, 'start_period': periods[start], 'end_period': periods[start + duration - 1],
                       'duration_months': duration, 'profile': profile, 'severity': severity,
                       'injection_parameters': _parameters(kind, severity, target)})
    return events


def event_for_period(event, period):
    if not event['start_period'] <= period <= event['end_period']:
        return None
    sy, sm = map(int, event['start_period'].split('-'))
    py, pm = map(int, period.split('-'))
    offset = (py - sy) * 12 + pm - sm
    strength = (offset + 1) / event['duration_months'] if event['profile'] == 'gradual' else 1.0
    return {'anomaly_type': event['anomaly_type'], 'strength': strength, **event['injection_parameters']}


def _cost(consumption, row, tariff):
    price = tariff['price_per_unit_rub']
    if row['resource_code'] == 'electricity' and tariff['night_price_rub'] is not None:
        fraction = row['night_share_pct'] / 100
        price = (1 - fraction) * price + fraction * tariff['night_price_rub']
    return round(consumption * price, 2)


def generate_research_dataset(seed=42, *, office_count=30, months=12, end_period=None,
                              anomaly_seed=2026, anomaly_office_fraction=0.15,
                              allowed_anomaly_types=TYPES, severity_distribution=None, duration_range=(1, 6)):
    """Return (observable dataset, private labels); no injection when fraction is zero."""
    dataset = generate_dataset(seed, office_count=office_count, months=months, end_period=end_period, consumption_model='physical')
    events = plan_events(dataset, anomaly_seed=anomaly_seed, anomaly_office_fraction=anomaly_office_fraction,
                         allowed_anomaly_types=allowed_anomaly_types, severity_distribution=severity_distribution, duration_range=duration_range)
    by_office = {e['office_id']: e for e in events}
    offices = {o['id']: o for o in dataset['post_offices']}
    regions = {r['id']: r for r in dataset['regions']}
    eq_map = group_equipment_by_office(dataset['office_equipment'])
    tariffs = {(t['region_id'], t['resource_code']): t for t in dataset['tariffs']}
    resources = defaultdict(list)
    for meter in dataset['meters']:
        resources[meter['office_id']].append(meter['resource_code'])
    observed_cache = {}
    running = {}
    labels = []
    for row in dataset['meter_readings']:
        oid, period, code, mid = row['office_id'], row['period'], row['resource_code'], row['meter_id']
        baseline, baseline_cost = row['consumption'], row['cost_rub']
        if mid not in running:
            running[mid] = round(row['reading_value'] - baseline, 2)
        event = by_office.get(oid)
        active = event_for_period(event, period) if event else None
        if active:
            key = (oid, period)
            if key not in observed_cache:
                office = offices[oid]
                temperature = regions[office['region_id']]['monthly_temps_c'][period]
                observed_cache[key] = calculate_month(seed, office, eq_map[oid], period, temperature, resources[oid], active)
            observed = observed_cache[key]
            row['consumption'] = round(max(0.0, observed['resources'][code]), 2)
            row['night_share_pct'] = observed['night_share'].get(code, 0.0)
            row['cost_rub'] = _cost(row['consumption'], row, tariffs[(offices[oid]['region_id'], code)])
        running[mid] = round(running[mid] + row['consumption'], 2)
        row['reading_value'] = running[mid]
        delta = round(row['consumption'] - baseline, 2)
        labels.append({'office_id': oid, 'meter_id': mid, 'period': period, 'resource_code': code,
                       'event_id': event['event_id'] if active else None, 'event_active': bool(active),
                       'is_anomaly': delta > 0, 'baseline_consumption': baseline,
                       'observed_consumption': row['consumption'], 'excess_consumption': delta,
                       'relative_excess': round(delta / baseline, 6) if baseline else None,
                       'baseline_cost_rub': baseline_cost, 'observed_cost_rub': row['cost_rub'],
                       'excess_cost_rub': round(row['cost_rub'] - baseline_cost, 2)})
    for meter in dataset['meters']:
        if meter['id'] in running:
            meter['last_reading_value'] = running[meter['id']]
    return dataset, {'events': events, 'observations': labels}


def summarize(dataset, truth):
    events, rows = truth['events'], truth['observations']
    totals = Counter(row['resource_code'] for row in rows)
    positives = Counter(row['resource_code'] for row in rows if row['is_anomaly'])
    excess = defaultdict(float)
    for row in rows:
        excess[row['resource_code']] += row['excess_consumption']
    return {'offices': len(dataset['post_offices']), 'readings': len(rows), 'events': len(events),
            'affected_offices': len({e['office_id'] for e in events}), 'anomalous_observations': sum(positives.values()),
            'anomaly_fraction': sum(positives.values()) / len(rows) if rows else 0,
            'anomaly_fraction_by_resource': {k: positives[k] / v for k, v in totals.items()},
            'types': dict(Counter(e['anomaly_type'] for e in events)),
            'severities': dict(Counter(e['severity'] for e in events)),
            'excess_by_resource': {k: round(v, 2) for k, v in excess.items()},
            'financial_effect_rub': round(sum(row['excess_cost_rub'] for row in rows), 2)}


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    p = argparse.ArgumentParser(description='Synthetic anomaly research generator')
    p.add_argument('--seed', type=int, default=42); p.add_argument('--anomaly-seed', type=int, default=2026)
    p.add_argument('--offices', type=int, default=30); p.add_argument('--months', type=int, default=12)
    p.add_argument('--end-period'); p.add_argument('--anomaly-office-fraction', type=float, default=0.15)
    p.add_argument('--output'); p.add_argument('--labels-output'); p.add_argument('--summary-only', action='store_true')
    args = p.parse_args()
    if (args.output is None) != (args.labels_output is None) or (args.summary_only and args.output):
        p.error('provide both --output and --labels-output, or --summary-only')
    if args.output and Path(args.output).resolve() == Path(args.labels_output).resolve():
        p.error('output and labels-output must be different files')
    try:
        dataset, truth = generate_research_dataset(args.seed, office_count=args.offices, months=args.months,
            end_period=args.end_period, anomaly_seed=args.anomaly_seed, anomaly_office_fraction=args.anomaly_office_fraction)
    except (TypeError, ValueError) as exc:
        p.error(str(exc))
    if args.output:
        for path, obj in ((args.output, dataset), (args.labels_output, truth)):
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(obj, f, ensure_ascii=False, allow_nan=False)
    print(json.dumps(summarize(dataset, truth), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
