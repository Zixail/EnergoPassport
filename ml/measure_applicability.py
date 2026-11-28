"""Conservative, explainable evidence rules for the twelve catalogue measures."""
from ml.measure_catalog import CATALOG


def assess_measure(measure_id, office, equipment, predictions, readings):
    """Assess facts only; missing records are not proof that equipment is absent."""
    if measure_id not in CATALOG:
        raise ValueError('unknown measure')
    facts = []
    checks = []
    status = 'insufficient_data'
    oid = office.get('id')
    active = [e for e in equipment if e.get('condition_status') != 'disabled']
    def flag(obj, name):
        custom = obj.get('custom_fields')
        return obj.get(name) if name in obj else custom.get(name) if isinstance(custom, dict) else None
    def fact(source, field, value, unit=None, period=None):
        facts.append({'source': source, 'field': field, 'value': value, 'unit': unit,
                      'period': period, 'limitations': 'Требуется проверка источника.'})
    def items(*categories):
        return [e for e in active if e.get('category') in categories and
                isinstance(e.get('quantity'), (int, float)) and not isinstance(e.get('quantity'), bool) and e['quantity'] > 0]
    def positive(*resources):
        return [p for p in predictions if p.get('resource_code') in resources and p.get('prediction_available')
                and p.get('status') in ('anomaly', 'suspicious')
                and isinstance(p.get('estimated_excess_consumption'), (int, float))
                and not isinstance(p.get('estimated_excess_consumption'), bool)
                and p['estimated_excess_consumption'] > 0]
    def deviation(rows):
        for p in rows[-3:]:
            fact('statistical_estimate', 'estimated_excess_consumption',
                 p['estimated_excess_consumption'], p.get('unit'), p.get('period'))
    if measure_id == 'R01':
        lights = items('lighting')
        values = [str(flag(e, 'technology') or '').lower() for e in lights]
        nonled = {'fluorescent', 'incandescent', 'halogen', 'люминесцентная', 'лампа накаливания'}
        led = {'led', 'светодиодная'}
        if lights and all(v in led for v in values):
            status = 'not_applicable'
        elif any(v in nonled for v in values):
            status = 'applicable' if any(flag(e, 'replacement_possible') is True and str(flag(e, 'technology') or '').lower() in nonled for e in lights) else 'requires_verification'
        elif lights and any(e.get('condition_status') in ('wear', 'damaged') for e in lights):
            status = 'requires_verification'
        if lights: fact('equipment_fact', 'lighting_technology', values)
        checks = ['Проверить технологию, количество и возможность замены светильников.']
    elif measure_id == 'R02':
        it = items('it', 'computer', 'computers', 'cash_desk')
        states = [flag(e, 'energy_saving_enabled') for e in it]
        if it and all(v is True for v in states): status = 'not_applicable'
        elif any(v is False for v in states):
            status = 'applicable' if any(flag(e, 'energy_saving_enabled') is False and flag(e, 'sleep_allowed') is True for e in it) else 'requires_verification'
        elif it: status = 'requires_verification'
        if it: fact('equipment_fact', 'energy_saving_enabled', states)
        checks = ['Проверить режим работы и допустимость сна ИТ-оборудования.']
    elif measure_id == 'R03':
        rows=positive('electricity')
        night=[r for r in readings if r.get('resource_code')=='electricity' and r.get('night_share_pct') is not None]
        if rows and office.get('work_hours_per_week') is not None and night:
            status='requires_verification'; deviation(rows)
            fact('passport_fact','work_hours_per_week',office['work_hours_per_week'],'час/нед')
            fact('consumption_observation','night_share_pct',night[-1]['night_share_pct'],'%',night[-1].get('period'))
        checks=['Сопоставить почасовые данные с рабочим графиком; ночная доля сама по себе не доказывает простой.']
    elif measure_id == 'R04':
        source=office.get('heating_source'); automation=office.get('has_weather_automation')
        if automation is True: status='not_applicable'
        elif source in ('central_tso','own_gas_boiler') and automation is False:
            status='applicable' if flag(office,'heating_control_possible') is True else 'requires_verification'
            fact('passport_fact','heating_source',source)
            fact('passport_fact','has_weather_automation',automation)
        checks=['Подтвердить возможность регулирования и согласование с поставщиком тепла.']
    elif measure_id == 'R05':
        rows=positive('heat','gas')
        measured=[r for r in readings if r.get('resource_code') in ('heat','gas') and r.get('indoor_temp_c') is not None]
        if rows and measured:
            status='requires_verification'; deviation(rows)
            r=measured[-1]; fact('consumption_observation','indoor_temp_c',r['indoor_temp_c'],'°C',r.get('period'))
        checks=['Измерить температуру и проверить погодные условия; перегрев не установлен.']
    elif measure_id == 'R06':
        rows=[p for p in positive('heat') if any(
            isinstance((p.get('evidence') or {}).get(channel), dict) and
            ((p.get('evidence') or {})[channel].get('relative_deviation') or 0) > 0
            for channel in ('climate', 'seasonal'))]
        area=office.get('area_sqm')
        if rows and office.get('wall_material') and isinstance(area,(int,float)) and not isinstance(area,bool) and area > 0:
            status='requires_verification'; deviation(rows); fact('passport_fact','wall_material',office['wall_material'])
        checks=['Обследовать ограждающие конструкции; перерасход не доказывает дефект.']
    elif measure_id == 'R07':
        condition=flag(office,'window_condition'); window=office.get('window_type')
        if condition in ('damaged','poor','wear'):
            status='requires_verification'; fact('passport_fact','window_condition',condition)
        elif flag(office,'has_windows') is False: status='not_applicable'
        elif window == 'wood_old':
            status='requires_verification'; fact('passport_fact','window_type',window)
        checks=['Проверить наличие, остекление и фактическое состояние окон.']
    elif measure_id == 'R08':
        if flag(office,'has_thermal_curtain') is True or flag(office,'has_entrance_zone') is False:
            status='not_applicable'
        elif flag(office,'has_entrance_zone') is True and office.get('has_cold_extension') is True:
            status='requires_verification'; fact('passport_fact','has_entrance_zone',True)
        checks=['Обследовать входную зону, интенсивность открытия и наличие тепловой завесы.']
    elif measure_id == 'R09':
        rows=positive('cold_water','hot_water')
        if rows: status='requires_verification'; deviation(rows)
        checks=['Проверить сеть и приборы; месячное отклонение не подтверждает утечку.']
    elif measure_id == 'R10':
        fixtures=items('plumbing','water_fixture','sanitary')
        if any(e.get('condition_status') in ('wear','damaged') for e in fixtures):
            status='requires_verification'; fact('equipment_fact','sanitary_equipment',len(fixtures),'шт')
        checks=['Проверить наличие и потенциал модернизации сантехники.']
    elif measure_id == 'R11':
        hvac=items('hvac','climate','air_conditioning','conditioner')
        if flag(office,'has_hvac') is False and not hvac: status='not_applicable'
        elif any(e.get('condition_status') in ('wear','damaged') for e in hvac):
            status='requires_verification'; fact('equipment_fact','hvac_condition','wear')
        checks=['Проверить наличие, состояние и историю обслуживания климатического оборудования.']
    elif measure_id == 'R12':
        source=office.get('heating_source')
        boilers=items('boiler','gas_boiler')
        if source == 'own_gas_boiler' or boilers:
            status='requires_verification'
            if source == 'own_gas_boiler': fact('passport_fact','heating_source',source)
            if boilers: fact('equipment_fact','boiler',len(boilers),'шт')
        elif flag(office,'has_boiler') is False: status='not_applicable'
        checks=['Подтвердить наличие и назначение котельного оборудования; газовый счётчик недостаточен.']
    return {'office_id': oid, 'catalog_id': measure_id, 'applicability_status': status,
            'evidence': facts, 'required_checks': checks,
            'infrastructure_confirmed': any(f['field'] in ('lighting_technology','energy_saving_enabled',
                'heating_source','wall_material','window_condition','window_type','has_entrance_zone',
                'sanitary_equipment','hvac_condition','boiler') for f in facts),
            'problem_evidence': bool(positive(*CATALOG[measure_id][3])),
            'economic_data_sufficient': None,
            'manual_verification_required': status in ('applicable','requires_verification','insufficient_data')}
