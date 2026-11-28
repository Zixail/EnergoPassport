"""Read-only data quality checks for full datasets and reduced analytics payloads."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
import math
from pathlib import Path
import sys

from ml.periods import month_number

UNITS = {'electricity': 'кВт·ч', 'heat': 'Гкал', 'cold_water': 'м³', 'hot_water': 'м³', 'gas': 'м³'}
RESOURCE_IDS = {1: 'electricity', 2: 'heat', 3: 'cold_water', 4: 'hot_water', 5: 'gas'}
ROUNDING_TOLERANCE = 0.021
COST_TOLERANCE = 0.021


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _id(value):
    return (type(value) is int and value > 0) or (isinstance(value, str) and bool(value.strip()))


def _date(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _period_text(number):
    return f'{number // 12:04d}-{number % 12 + 1:02d}'


def validate_dataset(dataset, *, config=None):
    """Return issues, summary and original reading indexes; never mutate the input.

    config: expected_periods (explicit inclusive list), deduplicate_identical (bool),
    min_history_months (optional positive int), spike_ratio (default 10).
    """
    if not isinstance(dataset, dict):
        raise TypeError('dataset must be a dictionary')
    config = {} if config is None else config
    if not isinstance(config, dict):
        raise TypeError('config must be a dictionary')
    allowed = {'expected_periods', 'deduplicate_identical', 'min_history_months', 'spike_ratio'}
    if set(config) - allowed:
        raise ValueError('unknown quality configuration')
    expected = config.get('expected_periods')
    if expected is not None:
        if not isinstance(expected, list) or not expected or any(month_number(p) is None for p in expected):
            raise ValueError('expected_periods must be a nonempty list of calendar months')
        nums = [month_number(p) for p in expected]
        if nums != list(range(nums[0], nums[-1]+1)):
            raise ValueError('expected_periods must be ordered consecutive months')
    minimum = config.get('min_history_months')
    if minimum is not None and (type(minimum) is not int or minimum <= 0):
        raise ValueError('min_history_months must be a positive integer')
    if type(config.get('deduplicate_identical', False)) is not bool:
        raise ValueError('deduplicate_identical must be boolean')
    spike = config.get('spike_ratio', 10.0)
    if not _number(spike) or spike <= 1:
        raise ValueError('spike_ratio must be greater than one')

    issues = []
    unavailable = set()
    quarantined = set()
    warned = set()
    duplicate_excluded = set()
    section_names = ('regions', 'resource_types', 'post_offices', 'office_equipment', 'meters', 'meter_readings', 'tariffs')
    sections = {}
    for name in section_names:
        value = dataset.get(name)
        if value is None:
            sections[name] = None
            unavailable.add(f'{name}: справочник или раздел отсутствует')
        elif not isinstance(value, list):
            sections[name] = None
            issues.append({'issue_code': 'INVALID_SECTION', 'severity': 'ERROR', 'entity_type': name,
                           'field': name, 'message': 'Раздел должен быть списком.', 'suggested_action': 'Исправить структуру входа.'})
        else:
            sections[name] = value
    readings = sections['meter_readings'] or []
    declared_periods = dataset.get('periods')
    declared_numbers = None
    if declared_periods is not None:
        if not isinstance(declared_periods, list) or not declared_periods or any(month_number(p) is None for p in declared_periods):
            issues.append({'issue_code':'INVALID_PERIODS','severity':'ERROR','entity_type':'periods','field':'periods','message':'??????? ?????? ???? ??????? ??????????? ???????.','suggested_action':'????????? ??????? ???????.'})
        else:
            numbers = [month_number(p) for p in declared_periods]
            if numbers != list(range(numbers[0],numbers[-1]+1)):
                issues.append({'issue_code':'INVALID_PERIODS','severity':'ERROR','entity_type':'periods','field':'periods','message':'??????? ?????? ???? ????????????????? ? ??????????????.','suggested_action':'????????? ??????? ???????.'})
            else: declared_numbers = set(numbers)

    def emit(code, severity, entity, row=None, field=None, message='', index=None, **extra):
        item = {'issue_code': code, 'severity': severity, 'entity_type': entity,
                'message': message, 'suggested_action': 'Проверить исходные данные.'}
        if isinstance(row, dict):
            for src, dest in (('id','entity_id'),('office_id','office_id'),('meter_id','meter_id'),('resource_code','resource_code'),('period','period')):
                if src in row and isinstance(row[src], (str, int)) and not isinstance(row[src], bool): item[dest] = row[src]
        if field is not None: item['field'] = field
        if index is not None:
            item['record_index'] = index
            if severity == 'ERROR': quarantined.add(index)
            elif severity == 'WARNING': warned.add(index)
        item.update(extra)
        issues.append(item)

    def index_section(name):
        result = {}
        items = sections[name]
        if items is None: return result
        grouped = defaultdict(list)
        for i, row in enumerate(items):
            if not isinstance(row, dict):
                emit('INVALID_RECORD', 'ERROR', name, field=None, message='Запись должна быть объектом.', index=i if name=='meter_readings' else None)
                continue
            identifier = row.get('id')
            if name != 'tariffs' or 'id' in row:
                if not _id(identifier):
                    emit('INVALID_ID', 'ERROR', name, row, 'id', 'Отсутствует или некорректен идентификатор.', index=i if name=='meter_readings' else None)
                else:
                    grouped[identifier].append(i)
                    result.setdefault(identifier, row)
        for identifier, indexes in grouped.items():
            if len(indexes) > 1 and not (name == 'meter_readings' and all(items[i] == items[indexes[0]] for i in indexes[1:])):
                for i in indexes:
                    emit('DUPLICATE_ID', 'ERROR', name, items[i], 'id', 'Идентификатор повторяется.', index=i if name=='meter_readings' else None)
                result.pop(identifier, None)
        return result

    region_map = index_section('regions')
    office_map = index_section('post_offices')
    meter_map = index_section('meters')
    resource_map = index_section('resource_types')
    index_section('office_equipment')
    index_section('tariffs')
    index_section('meter_readings')
    resource_codes = dict(RESOURCE_IDS)
    for key, value in resource_map.items():
        if isinstance(value.get('code'), str): resource_codes[key] = value['code']
    valid_codes = set(UNITS) | {r.get('code') for r in resource_map.values() if isinstance(r.get('code'), str)}
    units = dict(UNITS)
    for resource in resource_map.values():
        code, unit = resource.get('code'), resource.get('unit')
        if isinstance(code, str) and code in UNITS and unit is not None and unit != UNITS[code]:
            emit('INVALID_UNIT','ERROR','resource_types',resource,'unit','??????? ??????????? ?? ????????????? ???????? ???????.')
        elif isinstance(code, str) and code not in UNITS and isinstance(unit, str):
            units[code] = unit

    def code_for(row):
        code = row.get('resource_code')
        if code is not None and code != '':
            return code if isinstance(code, str) else None
        resource_id = row.get('resource_type_id')
        return resource_codes.get(resource_id) if _id(resource_id) else None

    def check_numeric(row, name, field, *, lo=None, hi=None, strict_positive=False, required=False, index=None):
        value = row.get(field)
        if value is None:
            if required: emit('MISSING_FIELD', 'ERROR', name, row, field, 'Отсутствует обязательное значение.', index)
            return False
        if not _number(value):
            emit('INVALID_NUMBER', 'ERROR', name, row, field, 'Ожидается конечное числовое значение без преобразования строк и bool.', index)
            return False
        if (lo is not None and value < lo) or (hi is not None and value > hi) or (strict_positive and value <= 0):
            emit('OUT_OF_RANGE', 'ERROR', name, row, field, 'Значение вне допустимого диапазона.', index)
            return False
        return True

    for office in (sections['post_offices'] or []):
        if not isinstance(office, dict): continue
        if sections['regions'] is not None and (not _id(office.get('region_id')) or office.get('region_id') not in region_map):
            emit('UNKNOWN_REGION', 'ERROR', 'post_offices', office, 'region_id', 'Регион отделения отсутствует или неоднозначен.')
        for field in ('region_id', 'area_sqm'):
            if field not in office or office[field] is None: emit('MISSING_FIELD','ERROR','post_offices',office,field,'??????????? ???????????? ????????.')
        for field, lo, hi, positive in [('area_sqm',0,None,True),('floors_total',1,None,False),('floor_num',1,None,False),('staff_count',0,None,False),('monthly_visitors',0,None,False),('work_hours_per_week',0,168,False),('workdays_per_week',0,7,False)]:
            if field in office: check_numeric(office,'post_offices',field,lo=lo,hi=hi,strict_positive=positive)
        for field in ('floors_total','floor_num','staff_count','monthly_visitors'):
            if field in office and type(office[field]) is not int: emit('INVALID_TYPE','ERROR','post_offices',office,field,'????????? ????? ?????.')
        if _number(office.get('floor_num')) and _number(office.get('floors_total')) and office['floor_num'] > office['floors_total']:
            emit('INVALID_FLOOR', 'ERROR', 'post_offices', office, 'floor_num', 'Этаж отделения превышает количество этажей.')

    for equipment in (sections['office_equipment'] or []):
        if not isinstance(equipment, dict): continue
        if sections['post_offices'] is not None and (not _id(equipment.get('office_id')) or equipment.get('office_id') not in office_map):
            emit('UNKNOWN_OFFICE', 'ERROR', 'office_equipment', equipment, 'office_id', 'Отделение оборудования не найдено.')
        for field in ('office_id','quantity','power_kw','avg_hours_per_day'):
            if field not in equipment or equipment[field] is None: emit('MISSING_FIELD','ERROR','office_equipment',equipment,field,'??????????? ???????????? ????????.')
        if 'quantity' in equipment and type(equipment['quantity']) is not int: emit('INVALID_TYPE','ERROR','office_equipment',equipment,'quantity','????????? ????? ?????.')
        for field, lo, hi in [('quantity',0,None),('power_kw',0,None),('avg_hours_per_day',0,24),('heat_emission_ratio',0,1)]:
            if field in equipment: check_numeric(equipment,'office_equipment',field,lo=lo,hi=hi)

    for meter in (sections['meters'] or []):
        if not isinstance(meter, dict): continue
        if sections['post_offices'] is not None and (not _id(meter.get('office_id')) or meter.get('office_id') not in office_map):
            emit('UNKNOWN_OFFICE', 'ERROR', 'meters', meter, 'office_id', 'Отделение счётчика не найдено.')
        code = code_for(meter)
        if sections['resource_types'] is not None and 'resource_type_id' in meter and (not _id(meter['resource_type_id']) or meter['resource_type_id'] not in resource_map):
            emit('UNKNOWN_RESOURCE_ID','ERROR','meters',meter,'resource_type_id','????????????? ??????? ?? ?????? ? ???????????.')
        if _id(meter.get('resource_type_id')) and meter['resource_type_id'] in resource_codes and meter.get('resource_code') and code != resource_codes[meter['resource_type_id']]:
            emit('RESOURCE_ID_MISMATCH','ERROR','meters',meter,'resource_type_id','????????????? ??????? ?? ????????????? ????.')
        if code not in valid_codes: emit('UNKNOWN_RESOURCE','ERROR','meters',meter,'resource_code','Неизвестный ресурс счётчика.')
        if meter.get('unit') is not None and code in units and meter['unit'] != units[code]:
            emit('INVALID_UNIT','ERROR','meters',meter,'unit','Единица не соответствует ресурсу.')
        for field in ('installed_at','next_verification_date'):
            if meter.get(field) is not None and not _date(meter[field]): emit('INVALID_DATE','ERROR','meters',meter,field,'Некорректная дата.')

    tariff_map = defaultdict(list)
    for tariff in (sections['tariffs'] or []):
        if not isinstance(tariff, dict): continue
        code = code_for(tariff)
        if sections['resource_types'] is not None and 'resource_type_id' in tariff and (not _id(tariff['resource_type_id']) or tariff['resource_type_id'] not in resource_map):
            emit('UNKNOWN_RESOURCE_ID','ERROR','tariffs',tariff,'resource_type_id','????????????? ??????? ?? ?????? ? ???????????.')
        if sections['regions'] is not None and (not _id(tariff.get('region_id')) or tariff.get('region_id') not in region_map):
            emit('UNKNOWN_REGION','ERROR','tariffs',tariff,'region_id','Регион тарифа не найден.')
        if _id(tariff.get('resource_type_id')) and tariff['resource_type_id'] in resource_codes and tariff.get('resource_code') and code != resource_codes[tariff['resource_type_id']]:
            emit('RESOURCE_ID_MISMATCH','ERROR','tariffs',tariff,'resource_type_id','????????????? ??????? ?? ????????????? ????.')
        if code not in valid_codes:
            emit('UNKNOWN_RESOURCE','ERROR','tariffs',tariff,'resource_code','Неизвестный ресурс тарифа.')
        price_valid = check_numeric(tariff,'tariffs','price_per_unit_rub',lo=0,required=True)
        night_valid = tariff.get('night_price_rub') is None or check_numeric(tariff,'tariffs','night_price_rub',lo=0)
        date_valid = True
        if tariff.get('valid_from') is not None and not _date(tariff['valid_from']):
            emit('INVALID_DATE','ERROR','tariffs',tariff,'valid_from','Некорректная дата тарифа.')
            date_valid = False
        if price_valid and night_valid and date_valid and code in valid_codes:
            tariff_map[(tariff.get('region_id') if _id(tariff.get('region_id')) else None,code)].append(tariff)

    groups = defaultdict(list)
    for i, row in enumerate(readings):
        if not isinstance(row, dict): continue
        for key in ('office_id','period','consumption'):
            if key not in row or row[key] is None:
                emit('MISSING_FIELD','ERROR','meter_readings',row,key,'Отсутствует обязательное значение.',i)
        if not _id(row.get('office_id')):
            emit('INVALID_ID','ERROR','meter_readings',row,'office_id','Некорректный идентификатор отделения.',i)
        if sections['post_offices'] is not None and (not _id(row.get('office_id')) or row.get('office_id') not in office_map):
            emit('UNKNOWN_OFFICE','ERROR','meter_readings',row,'office_id','Отделение показания не найдено.',i)
        meter_id = row.get('meter_id')
        meter = meter_map.get(meter_id) if _id(meter_id) else None
        if meter_id is None:
            unavailable.add('meter_id: невозможно надёжно различить несколько счётчиков одного ресурса')
        elif not _id(meter_id):
            emit('INVALID_ID','ERROR','meter_readings',row,'meter_id','Некорректный идентификатор счётчика.',i)
        elif sections['meters'] is not None and meter is None:
            emit('UNKNOWN_METER','ERROR','meter_readings',row,'meter_id','Счётчик отсутствует или неоднозначен.',i)
        code = code_for(row)
        if code not in valid_codes:
            emit('UNKNOWN_RESOURCE','ERROR','meter_readings',row,'resource_code','Неизвестный ресурс показания.',i)
        resource_id = row.get('resource_type_id')
        if sections['resource_types'] is not None and 'resource_type_id' in row and (not _id(resource_id) or resource_id not in resource_map):
            emit('UNKNOWN_RESOURCE_ID','ERROR','meter_readings',row,'resource_type_id','????????????? ??????? ?? ?????? ? ???????????.',i)
        if _id(resource_id) and resource_id in resource_codes and row.get('resource_code') and code != resource_codes[resource_id]:
            emit('RESOURCE_ID_MISMATCH','ERROR','meter_readings',row,'resource_type_id','????????????? ??????? ?? ????????????? ????.',i)
        if meter is not None:
            if row.get('office_id') != meter.get('office_id'):
                emit('METER_OFFICE_MISMATCH','ERROR','meter_readings',row,'office_id','Отделение не совпадает с отделением счётчика.',i)
            if code != code_for(meter):
                emit('METER_RESOURCE_MISMATCH','ERROR','meter_readings',row,'resource_code','Ресурс не совпадает с ресурсом счётчика.',i)
        if row.get('unit') is not None and code in units and row['unit'] != units[code]:
            emit('INVALID_UNIT','ERROR','meter_readings',row,'unit','Единица не соответствует ресурсу.',i)
        elif 'unit' not in row: unavailable.add('unit: проверка единиц показаний недоступна')
        if row.get('created_at') is not None:
            try:
                if not isinstance(row['created_at'], str): raise ValueError
                datetime.fromisoformat(row['created_at'].replace('Z', '+00:00'))
            except ValueError:
                emit('INVALID_DATE','ERROR','meter_readings',row,'created_at','???????????? ???? ? ????? ??????.',i)
        period = month_number(row.get('period'))
        if expected is not None and period is not None and not month_number(expected[0]) <= period <= month_number(expected[-1]):
            emit('PERIOD_OUTSIDE_EXPECTED','WARNING','meter_readings',row,'period','????????? ????????? ??? ????????? ?????????.',i)
        if declared_numbers is not None and period is not None and period not in declared_numbers:
            emit('PERIOD_OUTSIDE_DECLARED','WARNING','meter_readings',row,'period','????? ????????? ??????????? ? ???????? ????????.',i)
        if meter is not None and period is not None:
            installed = _date(meter.get('installed_at'))
            if installed is not None and period < installed.year*12+installed.month-1:
                emit('READING_BEFORE_INSTALLATION','ERROR','meter_readings',row,'period','????????? ???????????? ????????? ????????.',i)
        if period is None: emit('INVALID_PERIOD','ERROR','meter_readings',row,'period','Ожидается календарный месяц YYYY-MM.',i)
        if row.get('consumption') is not None: check_numeric(row,'meter_readings','consumption',lo=0,index=i)
        if 'reading_value' in row and row['reading_value'] is not None: check_numeric(row,'meter_readings','reading_value',lo=0,index=i)
        else: unavailable.add('reading_value: проверка накопительных показаний недоступна для части записей')
        if sections['meters'] is not None and row.get('cost_rub') is None: emit('MISSING_FIELD','ERROR','meter_readings',row,'cost_rub','??????????? ?????????.',i)
        if 'night_share_pct' in row and row['night_share_pct'] is not None: check_numeric(row,'meter_readings','night_share_pct',lo=0,hi=100,index=i)
        if 'cost_rub' in row and row['cost_rub'] is not None: check_numeric(row,'meter_readings','cost_rub',lo=0,index=i)
        for field in ('outdoor_temp_c','indoor_temp_c','equipment_heat_kw','monthly_visitors'):
            if row.get(field) is not None: check_numeric(row,'meter_readings',field,lo=0 if field in ('equipment_heat_kw','monthly_visitors') else None,index=i)
        if period is not None:
            key = ('meter', meter_id, period) if _id(meter_id) else ('reduced', row.get('office_id') if _id(row.get('office_id')) else None, code, period)
            groups[key].append(i)
        office = office_map.get(row.get('office_id')) if _id(row.get('office_id')) else None
        if sections['tariffs'] is not None and office is not None and code in valid_codes and period is not None:
            tariffs = tariff_map.get((office.get('region_id') if _id(office.get('region_id')) else None,code), [])
            if not tariffs:
                emit('MISSING_TARIFF','WARNING','meter_readings',row,'resource_code','Нет доступного тарифа региона и ресурса.',i)
            elif len(tariffs) != 1:
                unavailable.add('tariff_history: несколько тарифов; применимость без истории не определена')
            else:
                tariff=tariffs[0]
                valid_from=_date(tariff.get('valid_from')) if tariff.get('valid_from') else None
                if valid_from and ((valid_from.year*12+valid_from.month-1) > period or ((valid_from.year*12+valid_from.month-1) == period and valid_from.day > 1)):
                    unavailable.add('tariff_history: тариф начинается после показания; историческую стоимость проверить нельзя')
                elif code == 'electricity' and (tariff.get('night_price_rub') is None or not _number(row.get('night_share_pct')) or not 0 <= row['night_share_pct'] <= 100):
                    unavailable.add('night_tariff: нет ночной цены или допустимой ночной доли')
                elif _number(row.get('cost_rub')) and _number(row.get('consumption')) and row['consumption'] >= 0:
                    price=tariff['price_per_unit_rub']
                    if code=='electricity':
                        fraction=row['night_share_pct']/100
                        price=price*(1-fraction)+tariff['night_price_rub']*fraction
                    if abs(row['cost_rub']-round(row['consumption']*price,2)) > COST_TOLERANCE:
                        emit('COST_MISMATCH','ERROR','meter_readings',row,'cost_rub','Стоимость не совпадает с тарифом и объёмом.',i)
        elif sections['tariffs'] is None or office is None:
            unavailable.add('cost: нет тарифа или региона отделения')

    # Semantic duplicates ignore transport identifiers and ingestion metadata.
    ignored = {'id','created_by','created_at','source'}
    for key, indices in groups.items():
        if len(indices) < 2: continue
        if key[0] == 'reduced':
            unavailable.add('duplicates: ??????????? office/resource/period ????? ?????????? ? ?????? ?????????')
            continue
        copies=[{k:v for k,v in readings[j].items() if k not in ignored} for j in indices]
        identical=all(item == copies[0] for item in copies[1:])
        code='IDENTICAL_DUPLICATE' if identical else 'CONFLICTING_DUPLICATE'
        severity='INFO' if identical else 'ERROR'
        for j in indices:
            emit(code,severity,'meter_readings',readings[j],None,'Идентичная повторная запись.' if identical else 'Неоднозначные показания за один месяц.',j)
        if identical and config.get('deduplicate_identical',False): duplicate_excluded.update(indices[1:])

    series = defaultdict(list)
    presence = defaultdict(dict)
    for key, indices in groups.items():
        presence[key[:-1]][key[-1]] = indices
        if len(indices) == 1:
            j=indices[0]; row=readings[j]
            if j not in quarantined:
                series[key[:-1]].append((key[-1],j,row))
    if sections['meters'] is not None:
        for meter_id in meter_map:
            if ('meter', meter_id) not in presence:
                if expected is not None: presence[('meter', meter_id)] = {}
                else: unavailable.add('empty_meter: ???????? ??? ????????? ?????? ????????? ??? ?????????? ?????????')
    expected_count = 0
    present_count = 0
    for series_key, months_present in presence.items():
        entries = series[series_key]
        entries.sort(key=lambda x:x[0])
        if expected is not None:
            start,end=month_number(expected[0]),month_number(expected[-1])
            if series_key[0] == 'meter':
                installed = _date(meter_map.get(series_key[1],{}).get('installed_at'))
                if installed is not None: start=max(start,installed.year*12+installed.month-1)
        else:
            start,end=min(months_present),max(months_present)
        if start > end:
            continue
        missing = [n for n in range(start,end+1) if n not in months_present]
        expected_count += end-start+1
        present_count += sum(start <= n <= end for n in months_present)
        exemplar = readings[months_present[min(months_present)][0]] if months_present else meter_map[series_key[1]]
        for n in missing:
            emit('MISSING_MONTH','WARNING','meter_readings',exemplar,'period','??? ????????? ?? ????????? ?????.',None,period=_period_text(n),entity_id=None,meter_id=series_key[1] if series_key[0]=='meter' else exemplar.get('meter_id'))
        if not entries:
            continue
        if minimum is not None and len(entries)<minimum:
            emit('INCOMPLETE_HISTORY','WARNING','meter_readings',exemplar,'period','Недостаточно месяцев истории.',entries[0][1])
        for (n1,i1,prev),(n2,i2,current) in zip(entries,entries[1:]):
            if n2 != n1+1: continue
            if _number(prev.get('reading_value')) and _number(current.get('reading_value')):
                diff=current['reading_value']-prev['reading_value']
                if diff < -ROUNDING_TOLERANCE:
                    emit('METER_RESET','WARNING','meter_readings',current,'reading_value','Показание уменьшилось; возможна замена или сброс счётчика.',i2)
                elif _number(current.get('consumption')) and abs(diff-current['consumption'])>ROUNDING_TOLERANCE:
                    emit('READING_DELTA_MISMATCH','ERROR','meter_readings',current,'reading_value','Разница накопительных показаний не равна расходу.',i2)
            a,b=prev.get('consumption'),current.get('consumption')
            if _number(a) and _number(b) and a>0 and b/a >= spike:
                emit('CONSUMPTION_SPIKE','WARNING','meter_readings',current,'consumption','Резкий рост расхода требует проверки, но сам по себе не является ошибкой.',i2)
        if len(entries)>=6:
            vals=[r.get('consumption') for _,_,r in entries]
            if all(_number(v) and v > 0 and v == vals[0] for v in vals):
                emit('CONSTANT_SERIES','WARNING','meter_readings',exemplar,'consumption','Длительный постоянный ненулевой ряд требует проверки.',entries[0][1])
    if expected is None:
        unavailable.add('series_edges: внешние границы истории счётчика не заданы; проверяются только внутренние пропуски')
    safe = [i for i in range(len(readings)) if i not in quarantined and i not in duplicate_excluded]
    severity_counts = Counter(x['severity'] for x in issues)
    issue_counts = Counter(x['issue_code'] for x in issues)
    problem_records = {x['record_index'] for x in issues if 'record_index' in x}
    summary = {'checked_entities': {k: len(v) for k,v in sections.items() if v is not None},
               'checked_readings':len(readings), 'issues_by_severity': {s:severity_counts[s] for s in ('ERROR','WARNING','INFO')},
               'issues_by_code':dict(sorted(issue_counts.items())), 'unique_problem_readings':len(problem_records),
               'unique_identified_problem_entities':len({(x['entity_type'],x['entity_id']) for x in issues if x.get('entity_id') is not None and isinstance(x.get('entity_id'),(int,str))}),
               'quarantined_readings':len(quarantined), 'eligible_fraction':len(safe)/len(readings) if readings else None,
               'warning_fraction':len(warned-quarantined)/len(readings) if readings else None,
               'series_completeness':present_count/expected_count if expected_count else None,
               'series_expected_months':expected_count, 'series_present_months':present_count}
    return {'issues':issues, 'summary':summary, 'quarantine_reading_ids':[readings[i].get('id') if isinstance(readings[i],dict) else None for i in sorted(quarantined)], 'quarantine_reading_indexes':sorted(quarantined),
            'warning_reading_indexes':sorted(warned-quarantined), 'safe_reading_indexes':safe,
            'unavailable_checks':sorted(unavailable)}


def main():
    if hasattr(sys.stdout,'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(description='Read-only quality validation')
    p.add_argument('--input',required=True); p.add_argument('--output')
    args=p.parse_args()
    if args.output and Path(args.output).resolve()==Path(args.input).resolve(): p.error('output must differ from input')
    with open(args.input,encoding='utf-8') as f: dataset=json.load(f)
    report=validate_dataset(dataset)
    if args.output:
        with open(args.output,'w',encoding='utf-8') as f: json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps({'summary':report['summary'],'unavailable_checks':report['unavailable_checks']},ensure_ascii=False,indent=2))


if __name__ == '__main__': main()
