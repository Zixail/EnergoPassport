"""Synthetic engineering approximations; see CONSUMPTION_MODEL.md for assumptions."""
import calendar
import hashlib
import math
import random

KWH_PER_GCAL = 1162.22
GAS_KWH_PER_M3 = 9.5
BOILER_EFFICIENCY = 0.90
HEAT_LOSS_KW_M2_K = 0.0015
BASE_TEMP_C = 18.0


def _random(seed, *keys):
    digest = hashlib.sha256('|'.join(map(str, (seed, *keys))).encode()).digest()
    return random.Random(int.from_bytes(digest[:16], 'big'))


def regional_temperature(seed, region, period, seasonal):
    year = period[:4]
    annual = _random(seed, 'year', region, year).uniform(-1.0, 1.0)
    monthly = _random(seed, 'weather', region, period).uniform(-1.5, 1.5)
    return round(max(-40.0, min(40.0, seasonal + annual + monthly)), 2)


def equipment_energy(quantity, power_kw, hours, load=1.0):
    return quantity * power_kw * hours * load


def heat_balance(area, coefficient, temperature, days, gains, base_temperature=BASE_TEMP_C):
    gross = area * coefficient * max(0.0, base_temperature - temperature) * days * 24
    return gross, max(0.0, gross - gains)


def calculate_month(seed, office, equipment, period, regional_temp, resources, event=None):
    """Return private diagnostics and monthly resource totals, without modifying inputs."""
    year, month = map(int, period.split('-'))
    days = calendar.monthrange(year, month)[1]
    oid = office['id']
    fixed = _random(seed, 'office', oid)
    insulation = fixed.uniform(0.88, 1.12)
    efficiency = fixed.uniform(0.92, 1.08)
    local_temp = fixed.uniform(-0.5, 0.5)
    habits = fixed.uniform(0.92, 1.08)
    monthly = _random(seed, 'operation', oid, period)
    noise = _random(seed, 'noise', oid, period)
    workdays = sum(calendar.weekday(year, month, d) != 6 for d in range(1, days + 1))
    daily_hours = min(24.0, max(0.0, office['work_hours_per_week'] / 6.0))
    work_hours = workdays * daily_hours
    visitors = round(max(0, office['monthly_visitors'] * workdays / 26 * (1 + 0.12 * math.cos((month - 12) * math.pi / 6)) * monthly.uniform(0.96, 1.04)))
    temperature = round(regional_temp + local_temp, 2)
    components = {'it': 0.0, 'lighting': 0.0, 'cooling': 0.0, 'ventilation': 0.0, 'other': 0.0, 'base': 0.0}
    gains = 0.0
    for item in equipment:
        category = item['category']
        if category == 'heater':
            continue  # electric heating is supplied by the heat balance below
        power = item['quantity'] * item['power_kw']
        if category == 'it_server':
            hours, load, key = days * min(24, item['avg_hours_per_day']), 0.75, 'it'
        elif category == 'lighting':
            hours, load, key = workdays * min(daily_hours, item['avg_hours_per_day']), 0.75 + 0.2 * math.cos((month - 12) * math.pi / 6), 'lighting'
        elif category == 'hvac':
            hours, load, key = work_hours, min(1.0, max(0.0, (temperature - 20) / 10)) * min(1.0, 0.7 + visitors / max(1, office['monthly_visitors']) * 0.3), 'cooling'
        elif category == 'thermal_curtain':
            hours, load, key = workdays * min(daily_hours, item['avg_hours_per_day']), min(1.0, max(0.0, (15 - temperature) / 25)), 'other'
        else:
            hours, load, key = workdays * min(daily_hours, item['avg_hours_per_day']), 0.7, 'other'
        energy = power * hours * load * efficiency
        components[key] += energy
        if category != 'hvac':
            gains += energy * item.get('heat_emission_ratio', 0.8) * 0.6
    components['base'] = 0.025 * days * 24 * habits
    gains += components['base'] * 0.6
    gains += (office['staff_count'] * work_hours * 0.10 + visitors * 0.25 * 0.10) * 0.6
    wall = {'monolith': 0.90, 'brick': 1.0, 'panel': 1.05, 'wood': 1.16}.get(office['wall_material'], 1.0)
    window = {'pvc_energy': 0.91, 'pvc_single': 1.0, 'wood_old': 1.23}.get(office['window_type'], 1.0)
    coefficient = HEAT_LOSS_KW_M2_K * insulation * wall * window * (1.11 if office['has_cold_extension'] else 1.0)
    # The event is private simulation input, never added to public records.
    event = event or {}
    kind = event.get('anomaly_type')
    strength = event.get('strength', 0.0)
    variation = noise.uniform(0.97, 1.03)
    extra_electricity = 0.0
    extra_night_electricity = 0.0
    balance_temperature = BASE_TEMP_C
    if kind == 'unauthorized_electrical_load':
        extra_electricity = event['extra_power_kw'] * event['hours_per_day'] * days * strength
        extra_night_electricity = extra_electricity * event.get('night_fraction', 0.5)
        gains += extra_electricity * 0.6
    elif kind == 'equipment_no_sleep':
        cash_power = sum(e['quantity'] * e['power_kw'] for e in equipment if e['category'] == 'cash_desk')
        extra_hours = min(max(0.0, 24.0 - daily_hours), event['extra_hours_per_day'] * strength)
        extra_electricity = cash_power * workdays * extra_hours * 0.7 * efficiency
        extra_night_electricity = extra_electricity
        gains += extra_electricity * 0.92 * 0.6
    elif kind == 'inefficient_lighting':
        extra_electricity = components['lighting'] * event['power_increase_fraction'] * strength * variation
        lighting = [e for e in equipment if e['category'] == 'lighting']
        lighting_power = sum(e['quantity'] * e['power_kw'] for e in lighting)
        heat_ratio = (sum(e['quantity'] * e['power_kw'] * e['heat_emission_ratio'] for e in lighting) / lighting_power) if lighting_power else 0.0
        gains += extra_electricity * heat_ratio * 0.6
    elif kind == 'envelope_heat_loss':
        coefficient *= 1.0 + event['loss_increase_fraction'] * strength
    elif kind == 'overheating':
        # Do not introduce heating when the baseline balance has no heat demand.
        if heat_balance(office['area_sqm'], coefficient, temperature, days, gains)[1] > 0:
            balance_temperature += event['temperature_increase_c'] * strength
    elif kind == 'inefficient_cooling':
        extra_electricity = components['cooling'] * event['cooling_increase_fraction'] * strength * variation
    gross, net = heat_balance(office['area_sqm'], coefficient, temperature, days, gains, balance_temperature)
    net *= variation
    staff_water = office['staff_count'] * workdays * 20 * habits
    visitor_water = visitors * 2 * habits
    cleaning_water = office['area_sqm'] * workdays * 0.3 * habits
    total_water = (staff_water + visitor_water + cleaning_water) / 1000 * noise.uniform(0.97, 1.03)
    hot_fraction = 0.25 if 'hot_water' in resources else 0.0
    electricity = sum(components.values()) * variation + extra_electricity
    source = office['heating_source']
    if source == 'electric_heating':
        electricity += net
    totals = {'electricity': electricity, 'heat': net / KWH_PER_GCAL if source == 'central_tso' else 0.0,
              'gas': net / (GAS_KWH_PER_M3 * (BOILER_EFFICIENCY * (1 - event.get('efficiency_reduction_fraction', 0) * strength) if kind == 'boiler_efficiency_degradation' else BOILER_EFFICIENCY)) if source == 'own_gas_boiler' else 0.0,
              'cold_water': total_water * (1 - hot_fraction), 'hot_water': total_water * hot_fraction}
    if kind == 'water_leak' and event['target_resource_code'] in resources:
        totals[event['target_resource_code']] += event['leak_liters_per_hour'] * event['hours_per_day'] * days * strength / 1000.0
    if kind == 'consumption_spike' and event['target_resource_code'] in resources:
        totals[event['target_resource_code']] *= 1.0 + event['increase_fraction'] * strength
    # Diagnostics reflect the modified component; these values never enter the dataset.
    displayed_components = dict(components)
    if kind == 'unauthorized_electrical_load':
        displayed_components['unauthorized'] = extra_electricity / variation
    elif kind == 'equipment_no_sleep':
        displayed_components['other'] += extra_electricity / variation
    elif kind == 'inefficient_lighting':
        displayed_components['lighting'] += extra_electricity / variation
    elif kind == 'inefficient_cooling':
        displayed_components['cooling'] += extra_electricity / variation
    # Preserve the existing rounded percentage tariff representation.
    night_pct = 30.0
    if extra_night_electricity and totals['electricity'] > 0:
        night_pct = round((0.3 * (totals['electricity'] - extra_electricity) + extra_night_electricity) / totals['electricity'] * 100, 1)
    return {'resources': {k: v for k, v in totals.items() if k in resources},
            'night_share': {'electricity': night_pct, 'heat': 33.0, 'gas': 33.0, 'cold_water': 10.0, 'hot_water': 7.0},
            'outdoor_temp_c': temperature, 'visitors': visitors, 'workdays': workdays,
            'work_hours': work_hours, 'electricity_components': displayed_components,
            'gross_heat_kwh': gross, 'useful_gains_kwh': gains, 'net_heat_kwh': net,
            'water_liters': {'staff': staff_water, 'visitors': visitor_water, 'cleaning': cleaning_water}}
