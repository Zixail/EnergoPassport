"""Algorithm-independent, causally ordered energy features; no labels are accepted."""
from __future__ import annotations

import bisect
import calendar
from collections import Counter, defaultdict
import math
import statistics
import time

from ml.data_quality import validate_dataset
from ml.periods import month_number

RESOURCES = ('electricity', 'heat', 'cold_water', 'hot_water', 'gas')
RESOURCE_IDS = {1:'electricity',2:'heat',3:'cold_water',4:'hot_water',5:'gas'}
WATER = ('cold_water','hot_water')
KWH_PER_GCAL = 1162.22

# Explicit allowlist: no source field is copied automatically.
_GROUPS = {
    'base': ('consumption','cost_rub','calendar_days','meter_count','area_m2','staff_count','visitor_count','operating_hours','working_days','installed_power_kw'),
    'intensity': ('consumption_per_m2','consumption_per_staff','consumption_per_visitor','consumption_per_calendar_day','consumption_per_working_day','consumption_per_operating_hour','cost_per_m2','cost_per_visitor'),
    'electricity': ('equipment_nominal_kwh','average_power_kw','consumption_per_installed_kw','consumption_to_nominal'),
    'climate': ('outdoor_temperature_c','heating_degree_days','cooling_degree_days','heat_kwh_per_m2','heat_kwh_per_hdd','heat_kwh_per_m2_hdd'),
    'water': ('water_liters_per_staff','water_liters_per_visitor','water_liters_per_staff_workday','water_m3_per_m2','hot_water_fraction'),
    'calendar': ('month','month_sin','month_cos'),
    'history': ('lag_1','lag_3','lag_12','change_1','change_12','rolling_mean_3','rolling_median_3','rolling_median_6','rolling_median_12','rolling_mad_6','rolling_mad_12','history_count','historical_median_deviation','historical_absolute_deviation','historical_median_relative_deviation','robust_z','zero_mad'),
    'peer': ('peer_count','peer_median_per_m2','peer_mad_per_m2','peer_deviation_per_m2','peer_absolute_deviation_per_m2','peer_relative_deviation'),
}
_FEATURES = tuple(name for names in _GROUPS.values() for name in names)
_UNITS = {'cost_rub':'руб.','calendar_days':'дни','meter_count':'шт.','area_m2':'м²','staff_count':'чел.',
          'visitor_count':'посещений/мес.','operating_hours':'ч/мес.','working_days':'дней/мес.',
          'installed_power_kw':'кВт','equipment_nominal_kwh':'кВт·ч','average_power_kw':'кВт',
          'outdoor_temperature_c':'°C','heating_degree_days':'°C·дни','cooling_degree_days':'°C·дни',
          'heat_kwh_per_m2':'кВт·ч/м²','heat_kwh_per_hdd':'кВт·ч/(°C·день)',
          'heat_kwh_per_m2_hdd':'кВт·ч/(м²·°C·день)','water_liters_per_staff':'л/чел.',
          'water_liters_per_visitor':'л/посещение','water_liters_per_staff_workday':'л/(чел.·день)',
          'water_m3_per_m2':'м³/м²','hot_water_fraction':'доля','month':'месяц',
          'history_count':'мес.','peer_count':'отделений','month_sin':'безразмерная','month_cos':'безразмерная',
          'change_1':'доля','change_12':'доля','historical_median_relative_deviation':'доля','robust_z':'безразмерная',
          'peer_relative_deviation':'доля','consumption_to_nominal':'доля','zero_mad':'флаг'}
_RULES = {
    'consumption':'Сумма полных достоверных показаний ресурса за месяц.',
    'cost_rub':'Сумма стоимостей только при проверяемом действующем тарифе.',
    'meter_count':'Число ожидаемых счётчиков в полном реестре.',
    'area_m2':'Паспортная площадь, не историческая реконструкция.',
    'staff_count':'Паспортный штат на момент выгрузки.',
    'visitor_count':'Месячная оценка показания, иначе паспортная оценка; не подтверждение фактического потока.',
    'operating_hours':'Паспортные часы в неделю × календарные дни / 7.',
    'working_days':'Паспортные рабочие дни в неделю × календарные дни / 7, только при наличии поля.',
    'installed_power_kw':'Сумма количества × паспортной мощности, кВт.',
    'equipment_nominal_kwh':'Сумма количества × кВт × средние часы в сутки × календарные дни; паспортная оценка.',
    'average_power_kw':'Электроэнергия / (24 × календарные дни).',
    'consumption_per_installed_kw':'Электроэнергия / установленная мощность.',
    'consumption_to_nominal':'Электроэнергия / паспортная оценка.',
    'outdoor_temperature_c':'Совпадающая измеренная температура показаний, иначе отсутствует.',
    'heating_degree_days':'max(0, heating_base − температура) × дни.',
    'cooling_degree_days':'max(0, температура − cooling_base) × дни.',
    'heat_kwh_per_m2':'Тепло в Гкал × 1162.22 / м².',
    'heat_kwh_per_hdd':'Тепло в Гкал × 1162.22 / HDD.',
    'heat_kwh_per_m2_hdd':'Тепло в Гкал × 1162.22 / (м² × HDD).',
    'hot_water_fraction':'ГВС / (ХВС + ГВС), только оба полных показания.',
    'month_sin':'sin(2π(month−1)/12).','month_cos':'cos(2π(month−1)/12).',
    'history_count':'Число доступных полных предыдущих месяцев ряда.',
    'zero_mad':'Исторический MAD за 6 месяцев равен нулю.',
    'robust_z':'(расход − прошлая медиана 6 месяцев) / (1.4826 × MAD), при MAD > 0.',
    'peer_count':'Количество сопоставимых отделений за тот же закрытый месяц, без текущего.',
    'peer_median_per_m2':'Медиана расхода/м² других сопоставимых отделений.',
    'peer_mad_per_m2':'Медианное абсолютное отклонение расхода/м² других отделений.',
    'peer_deviation_per_m2':'Расход/м² минус медиана других отделений.',
    'peer_relative_deviation':'Отклонение / ненулевая медиана других отделений.',
}

_INPUTS = {
    'consumption':'полный набор показаний счётчиков', 'cost_rub':'полные показания, тарифы и параметры ночной доли',
    'calendar_days':'period', 'meter_count':'реестр счётчиков, даты установки', 'area_m2':'office.area_sqm',
    'staff_count':'office.staff_count', 'visitor_count':'reading.monthly_visitors либо office.monthly_visitors',
    'operating_hours':'office.work_hours_per_week, period', 'working_days':'office.workdays_per_week, period',
    'installed_power_kw':'equipment.quantity, equipment.power_kw',
    'consumption_per_m2':'consumption, area_m2','consumption_per_staff':'consumption, staff_count',
    'consumption_per_visitor':'consumption, visitor_count','consumption_per_calendar_day':'consumption, calendar_days',
    'consumption_per_working_day':'consumption, working_days','consumption_per_operating_hour':'consumption, operating_hours',
    'cost_per_m2':'cost_rub, area_m2','cost_per_visitor':'cost_rub, visitor_count',
    'equipment_nominal_kwh':'equipment.quantity, equipment.power_kw, equipment.avg_hours_per_day, calendar_days',
    'average_power_kw':'consumption, calendar_days','consumption_per_installed_kw':'consumption, installed_power_kw',
    'consumption_to_nominal':'consumption, equipment_nominal_kwh',
    'outdoor_temperature_c':'reading.outdoor_temp_c','heating_degree_days':'outdoor_temperature_c, calendar_days, heating_base_c',
    'cooling_degree_days':'outdoor_temperature_c, calendar_days, cooling_base_c',
    'heat_kwh_per_m2':'consumption, area_m2','heat_kwh_per_hdd':'consumption, heating_degree_days',
    'heat_kwh_per_m2_hdd':'consumption, area_m2, heating_degree_days',
    'water_liters_per_staff':'consumption, staff_count','water_liters_per_visitor':'consumption, visitor_count',
    'water_liters_per_staff_workday':'consumption, staff_count, working_days','water_m3_per_m2':'consumption, area_m2',
    'hot_water_fraction':'полные показания ХВС и ГВС за один месяц','month':'period','month_sin':'period','month_cos':'period',
    'history_count':'предыдущие полные наблюдения ряда',
    'peer_count':'отделения сети по месяцу, региону, площади, типу, расписанию и отоплению',
    'peer_median_per_m2':'peer_count, consumption_per_m2 других отделений',
    'peer_mad_per_m2':'peer_count, consumption_per_m2 других отделений',
    'peer_deviation_per_m2':'consumption_per_m2, peer_median_per_m2',
    'peer_absolute_deviation_per_m2':'peer_deviation_per_m2',
    'peer_relative_deviation':'peer_deviation_per_m2, peer_median_per_m2',
}
for _name in _GROUPS['history']:
    _INPUTS.setdefault(_name, 'текущий расход и предшествующие наблюдения полного ряда до месяца')
_UNITS.update({'consumption_per_m2':'ед. ресурса/м²','consumption_per_staff':'ед. ресурса/чел.',
    'consumption_per_visitor':'ед. ресурса/посещение','consumption_per_calendar_day':'ед. ресурса/день',
    'consumption_per_working_day':'ед. ресурса/рабочий день','consumption_per_operating_hour':'ед. ресурса/час',
    'cost_per_m2':'руб./м²','cost_per_visitor':'руб./посещение','consumption_per_installed_kw':'кВт·ч/кВт',
    'peer_median_per_m2':'ед. ресурса/м²','peer_mad_per_m2':'ед. ресурса/м²',
    'peer_deviation_per_m2':'ед. ресурса/м²','peer_absolute_deviation_per_m2':'ед. ресурса/м²','historical_absolute_deviation':'единица ресурса'})

def _rule(name):
    if name in _RULES: return _RULES[name]
    if name.startswith('consumption_per_'): return 'Расход / соответствующий положительный знаменатель.'
    if name.startswith('cost_per_'): return 'Стоимость / соответствующий положительный знаменатель.'
    if name.startswith('water_liters_'): return 'Вода в м³ × 1000 / соответствующий положительный знаменатель.'
    if name.startswith('lag_'): return 'Значение ровно за указанное число календарных месяцев до текущего.'
    if name.startswith('rolling_'): return 'Статистика предыдущих календарных месяцев окна; минимум 3 доступных значения.'
    if name.startswith('change_'): return '(текущее − календарный лаг) / ненулевой лаг.'
    if name.startswith('historical_'): return 'Отклонение от медианы предшествующих 6 месяцев; минимум 3 значения.'
    return 'Календарная или паспортная характеристика наблюдения.'


def feature_schema():
    schema=[]
    for group,names in _GROUPS.items():
        for name in names:
            applicable = list(RESOURCES)
            if group=='electricity': applicable=['electricity']
            if name.startswith('heat_kwh_'): applicable=['heat']
            if group=='water': applicable=list(WATER)
            if name=='hot_water_fraction': applicable=['hot_water']
            backend = 'unavailable' if name in ('meter_count','installed_power_kw','equipment_nominal_kwh','consumption_per_installed_kw','consumption_to_nominal','working_days','consumption_per_working_day','water_liters_per_staff_workday','cost_rub','cost_per_m2','cost_per_visitor') else 'partial'
            if name in ('month','month_sin','month_cos','calendar_days','area_m2','staff_count','visitor_count','operating_hours'): backend='available_if_present'
            schema.append({'name':name,'type':'boolean' if name=='zero_mad' else 'number',
                'unit':_UNITS.get(name,'единица ресурса' if name in ('consumption','lag_1','lag_3','lag_12','rolling_mean_3','rolling_median_3','rolling_median_6','rolling_median_12','rolling_mad_6','rolling_mad_12','historical_median_deviation') else 'единица ресурса / знаменатель'),
                'resources':applicable,'group':group,'required_inputs':_INPUTS[name], 'calculation':_rule(name),
                'missing_policy':'None и причина в missing_reasons; без импутации', 'backend_availability':backend,
                'leakage_risk':'snapshot_or_same_month_peers' if group=='peer' else 'snapshot' if name in ('area_m2','staff_count','visitor_count','operating_hours','working_days','installed_power_kw','equipment_nominal_kwh') else 'tariff' if name.startswith('cost') else 'none_known',
                'default_model_input':not name.startswith('cost')})
    return schema


def _number(value):
    return type(value) in (int,float) and math.isfinite(value)


def _code(row):
    code=row.get('resource_code')
    return code if isinstance(code,str) and code else RESOURCE_IDS.get(row.get('resource_type_id')) if type(row.get('resource_type_id')) is int else None


def _finite(value):
    return value if _number(value) else None


def _sum(values):
    try:
        return _finite(math.fsum(values))
    except (OverflowError, ValueError):
        return None



def _freeze(value):
    if isinstance(value,dict): return ('dict',frozenset((key,_freeze(item)) for key,item in value.items()))
    if isinstance(value,list): return ('list',tuple(_freeze(item) for item in value))
    if isinstance(value,tuple): return ('tuple',tuple(_freeze(item) for item in value))
    hash(value)
    return value

def _ratio(a,b):
    return _finite(a/b) if _number(a) and _number(b) and b>0 else None


def _median(values):
    if not values: return None
    values=sorted(values); n=len(values)
    return values[n//2] if n%2 else values[n//2-1]/2+values[n//2]/2


def _mad(values, median):
    return _median([abs(v-median) for v in values]) if values and median is not None else None


def _peer_mad(sorted_values, own, center):
    # Find middle absolute deviations with monotone interval counts: O(log² n), no pairwise matrix.
    size=len(sorted_values)-1
    def kth(k):
        lo,hi=0.0,max(abs(sorted_values[0]-center),abs(sorted_values[-1]-center))
        for _ in range(48):
            mid=lo+(hi-lo)/2
            count=bisect.bisect_right(sorted_values,center+mid)-bisect.bisect_left(sorted_values,center-mid)
            if abs(own-center)<=mid: count-=1
            if count>k: hi=mid
            else: lo=mid
        return hi
    return kth(size//2) if size%2 else (kth(size//2-1)+kth(size//2))/2


def build_features(dataset, *, config=None, quality_report=None):
    """Build month/office/resource rows; an externally supplied report must match this exact input ordering."""
    started=time.perf_counter()
    config={} if config is None else config
    if not isinstance(config,dict) or set(config)-{'heating_base_c','cooling_base_c','min_history','min_peers','assume_single_meter','confirm_gas_heating_by_passport','confirm_electric_heating_by_passport'}:
        raise ValueError('invalid feature configuration')
    heat_base=config.get('heating_base_c',18.0); cool_base=config.get('cooling_base_c',22.0)
    min_history=config.get('min_history',3); min_peers=config.get('min_peers',2)
    assume=config.get('assume_single_meter',False)
    confirm_gas=config.get('confirm_gas_heating_by_passport',False)
    confirm_elec=config.get('confirm_electric_heating_by_passport',False)
    if not _number(heat_base) or not _number(cool_base) or type(min_history) is not int or not 1<=min_history<=3 or type(min_peers) is not int or min_peers<1 or type(assume) is not bool or type(confirm_gas) is not bool or type(confirm_elec) is not bool:
        raise ValueError('invalid feature configuration values')
    q0=time.perf_counter()
    report=validate_dataset(dataset,config={'deduplicate_identical':True}) if quality_report is None else quality_report
    readings=dataset.get('meter_readings') or []
    if not isinstance(report,dict) or report.get('summary',{}).get('checked_readings') != len(readings) or not all(k in report for k in ('safe_reading_indexes','quarantine_reading_indexes','issues')):
        raise ValueError('quality_report must correspond to this exact dataset and ordering')
    quality_time=time.perf_counter()-q0
    aggregation_start=time.perf_counter()
    safe=set(report['safe_reading_indexes']); quarantined=set(report['quarantine_reading_indexes']); warnings=set(report.get('warning_reading_indexes',[]))
    if any(type(i) is not int or i<0 or i>=len(readings) for i in safe|quarantined) or safe & quarantined:
        raise ValueError('invalid quality report indexes')
    issues=report['issues']; office_errors=defaultdict(set); equipment_errors=set(); bad_meters=set(); bad_tariffs=set()
    unknown_equipment=False; unknown_meter=False
    for issue in issues:
        if issue.get('severity')!='ERROR': continue
        kind=issue.get('entity_type'); field=issue.get('field'); eid=issue.get('entity_id'); oid=issue.get('office_id')
        if kind=='post_offices': office_errors[eid].add(field)
        elif kind=='office_equipment':
            if oid is None: unknown_equipment=True
            else: equipment_errors.add(oid)
        elif kind=='meters':
            if eid is None: unknown_meter=True
            else: bad_meters.add(eid)
        elif kind=='tariffs': bad_tariffs.add(eid)
    offices={}
    for o in dataset.get('post_offices',[]) or []:
        if isinstance(o,dict) and isinstance(o.get('id'),(int,str)) and not isinstance(o.get('id'),bool):
            if o['id'] in offices: office_errors[o['id']].add('id')
            offices[o['id']]=o
    meters={}; expected=defaultdict(list); meter_section=isinstance(dataset.get('meters'),list)
    for m in dataset.get('meters',[]) or []:
        if not isinstance(m,dict): continue
        mid=m.get('id'); oid=m.get('office_id'); code=_code(m)
        if isinstance(mid,(int,str)) and not isinstance(mid,bool) and isinstance(oid,(int,str)) and code in RESOURCES:
            meters[mid]=m; expected[(oid,code)].append(m)
    equipment=defaultdict(list)
    equipment_section=isinstance(dataset.get('office_equipment'),list)
    for e in dataset.get('office_equipment',[]) or []:
        if isinstance(e,dict) and isinstance(e.get('office_id'),(int,str)) and not isinstance(e.get('office_id'),bool): equipment[e['office_id']].append(e)
    tariff_map=defaultdict(list)
    for t in dataset.get('tariffs',[]) or []:
        if isinstance(t,dict) and isinstance(t.get('region_id'),(int,str)) and _code(t) in RESOURCES:
            tariff_map[(t['region_id'],_code(t))].append(t)
    groups=defaultdict(list); excluded=[]
    for i,r in enumerate(readings):
        if not isinstance(r,dict): excluded.append({'record_index':i,'reason':'invalid_record'}); continue
        oid=r.get('office_id'); period=r.get('period'); num=month_number(period)
        mid=r.get('meter_id'); meter=meters.get(mid) if isinstance(mid,(int,str)) and not isinstance(mid,bool) else None
        code=_code(meter) if meter else _code(r)
        if not isinstance(oid,(int,str)) or isinstance(oid,bool) or code not in RESOURCES or num is None:
            excluded.append({'record_index':i,'reason':'invalid_key'}); continue
        groups[(oid,code,period)].append(i)
    rows=[]
    # Infer no missing observations before first/after last record; expected meter status remains explicit.
    for key in sorted(groups,key=lambda x:(type(x[0]).__name__,str(x[0]),x[1],x[2])):
        oid,code,period=key; indexes=groups[key]
        valid=[i for i in indexes if i in safe]
        if not valid:
            excluded.append({'office_id':oid,'resource_code':code,'period':period,'reason':'no_usable_readings','record_indexes':indexes})
            continue
        # Enforce semantic deduplication even when an external quality report lacks that option.
        chosen=[]; signatures=set(); fallback=[]
        for i in valid:
            r=readings[i]
            if len(valid)==1:
                chosen.append(i); continue
            signature={k:v for k,v in r.items() if k not in ('id','created_by','created_at','source')}
            try:
                encoded=_freeze(signature)
                if encoded in signatures: continue
                signatures.add(encoded)
            except (TypeError,ValueError):
                if any(signature==prev for prev in fallback): continue
                fallback.append(signature)
            chosen.append(i)
        members=[readings[i] for i in chosen]; all_mids=[r.get('meter_id') for r in members]
        office=offices.get(oid,{}); fields_bad=office_errors[oid]
        complete='unknown'; meter_count=None
        if meter_section:
            active=[]; ambiguous=unknown_meter
            for meter in expected.get((oid,code),[]):
                installed=meter.get('installed_at')
                if meter.get('is_active') is False or not isinstance(installed,str) or month_number(installed[:7]) is None or meter['id'] in bad_meters:
                    ambiguous=True; continue
                if month_number(installed[:7]) <= month_number(period): active.append(meter['id'])
            if not ambiguous and active:
                meter_count=len(active)
                complete='complete' if set(all_mids)==set(active) and len(all_mids)==len(active) else 'incomplete'
            elif not ambiguous and not active: complete='unknown'
        elif assume and len(chosen)==1 and members[0].get('meter_id') is None:
            complete='assumed_single_meter'; meter_count=1
        if any(i in quarantined for i in indexes): complete='incomplete'
        confirmed=complete in ('complete','assumed_single_meter')
        consumption=_sum(r['consumption'] for r in members) if confirmed else None
        costs=[r.get('cost_rub') for r in members]
        tariff_candidates=tariff_map.get((office.get('region_id'),code),[]) if isinstance(office.get('region_id'),(str,int)) else []
        tariff_ok=False
        if len(tariff_candidates)==1:
            t=tariff_candidates[0]; start=t.get('valid_from'); p=month_number(period)
            tariff_ok=(t.get('id') not in bad_tariffs and isinstance(start,str) and len(start)>=10 and month_number(start[:7]) is not None and (month_number(start[:7])<p or (month_number(start[:7])==p and start[8:10]=='01')) and _number(t.get('price_per_unit_rub')) and t['price_per_unit_rub']>=0 and (code!='electricity' or _number(t.get('night_price_rub'))))
        cost=_sum(costs) if confirmed and tariff_ok and all(_number(c) and c>=0 for c in costs) else None
        area=office.get('area_sqm'); area=area if _number(area) and area>0 and not fields_bad.intersection({'area_sqm','id'}) else None
        staff=office.get('staff_count'); staff=staff if type(staff) is int and staff>=0 and not fields_bad.intersection({'staff_count','id'}) else None
        visitors=[r.get('monthly_visitors') for r in members]
        visitor_source='monthly_reading' if all(_number(v) and v>=0 for v in visitors) and len(set(visitors))==1 else 'passport_estimate'
        visitor=visitors[0] if visitor_source=='monthly_reading' else office.get('monthly_visitors')
        if not _number(visitor) or visitor<0 or (visitor_source=='passport_estimate' and fields_bad.intersection({'monthly_visitors','id'})): visitor=None
        hours=office.get('work_hours_per_week'); hours=hours if _number(hours) and 0<=hours<=168 and not fields_bad.intersection({'work_hours_per_week','id'}) else None
        days_week=office.get('workdays_per_week'); days_week=days_week if _number(days_week) and 0<=days_week<=7 and not fields_bad.intersection({'workdays_per_week','id'}) else None
        year,month=map(int,period.split('-')); days=calendar.monthrange(year,month)[1]
        eq=equipment.get(oid,[]); eq_ok=equipment_section and oid not in equipment_errors and not unknown_equipment and 'id' not in fields_bad and all(_number(e.get('quantity')) and e['quantity']>=0 and _number(e.get('power_kw')) and e['power_kw']>=0 and _number(e.get('avg_hours_per_day')) and 0<=e['avg_hours_per_day']<=24 for e in eq)
        power=_sum(e['quantity']*e['power_kw'] for e in eq) if eq_ok else None
        nominal=_sum(e['quantity']*e['power_kw']*e['avg_hours_per_day']*days for e in eq) if eq_ok else None
        temps=[r.get('outdoor_temp_c') for r in members]
        temp=temps[0] if temps and all(_number(x) for x in temps) and len(set(temps))==1 else None
        hdd=_finite(max(0.0,heat_base-temp)*days) if temp is not None else None
        cdd=_finite(max(0.0,temp-cool_base)*days) if temp is not None else None
        op=hours*days/7 if hours is not None else None; work=days_week*days/7 if days_week is not None else None
        f={name:None for name in _FEATURES}; reasons={}
        f.update(consumption=consumption,cost_rub=cost,calendar_days=days,meter_count=meter_count,area_m2=area,staff_count=staff,visitor_count=visitor,operating_hours=op,working_days=work,installed_power_kw=power,
            consumption_per_m2=_ratio(consumption,area),consumption_per_staff=_ratio(consumption,staff),consumption_per_visitor=_ratio(consumption,visitor),consumption_per_calendar_day=_ratio(consumption,days),consumption_per_working_day=_ratio(consumption,work),consumption_per_operating_hour=_ratio(consumption,op),cost_per_m2=_ratio(cost,area),cost_per_visitor=_ratio(cost,visitor),
            outdoor_temperature_c=temp,heating_degree_days=hdd,cooling_degree_days=cdd,month=month,month_sin=math.sin(2*math.pi*(month-1)/12),month_cos=math.cos(2*math.pi*(month-1)/12))
        if code=='electricity':
            f.update(equipment_nominal_kwh=nominal,average_power_kw=_ratio(consumption,days*24),consumption_per_installed_kw=_ratio(consumption,power),consumption_to_nominal=_ratio(consumption,nominal))
        if code=='heat':
            kwh=_finite(consumption*KWH_PER_GCAL) if consumption is not None else None
            f.update(heat_kwh_per_m2=_ratio(kwh,area),heat_kwh_per_hdd=_ratio(kwh,hdd),heat_kwh_per_m2_hdd=_ratio(kwh,area*hdd if area is not None and hdd is not None else None))
        if code in WATER:
            liters=_finite(consumption*1000) if consumption is not None else None
            f.update(water_liters_per_staff=_ratio(liters,staff),water_liters_per_visitor=_ratio(liters,visitor),water_liters_per_staff_workday=_ratio(liters,staff*work if staff is not None and work is not None else None),water_m3_per_m2=_ratio(consumption,area))
        metadata={'completeness':complete,'expected_meter_count':meter_count,'observed_meter_count':len(chosen),'visitor_source':visitor_source if visitor is not None else None,'schedule_source':'passport_estimate' if op is not None else None,'quality_warning':any(i in warnings for i in chosen)}
        if confirm_gas and code=='gas' and office.get('heating_source')=='own_gas_boiler' and 'heating_source' not in fields_bad:
            metadata['gas_heating_confirmed']=True
        if confirm_elec and code=='electricity' and office.get('heating_source')=='electric_heating' and 'heating_source' not in fields_bad:
            metadata['electric_heating_confirmed']=True
        rows.append({'office_id':oid,'resource_code':code,'period':period,'features':f,'missing_reasons':reasons,'metadata':metadata})
    aggregation_time=time.perf_counter()-aggregation_start
    history_start=time.perf_counter()
    rowmap={(r['office_id'],r['resource_code'],r['period']):r for r in rows}
    by_series=defaultdict(list)
    for r in rows: by_series[(r['office_id'],r['resource_code'])].append(r)
    for sequence in by_series.values():
        sequence.sort(key=lambda r:r['period']); previous={}; count=0
        for row in sequence:
            num=month_number(row['period']); f=row['features']; current=f['consumption']
            f['history_count']=count
            for n in (1,3,12): f[f'lag_{n}']=previous.get(num-n)
            for n in (1,12):
                lag=f[f'lag_{n}']; f[f'change_{n}']=(current-lag)/lag if current is not None and lag is not None and lag>0 else None
            for n in (3,6,12):
                vals=[previous[x] for x in range(num-n,num) if x in previous]
                if len(vals)>=min_history:
                    med=_median(vals); f[f'rolling_median_{n}']=med
                    if n==3:
                        total=_sum(vals); f['rolling_mean_3']=total/len(vals) if total is not None else None
                    if n in (6,12): f[f'rolling_mad_{n}']=_mad(vals,med)
            median=f['rolling_median_6']; mad=f['rolling_mad_6']
            if current is not None and median is not None:
                delta=current-median; f['historical_median_deviation']=delta; f['historical_absolute_deviation']=abs(delta)
                f['historical_median_relative_deviation']=delta/median if median>0 else None
                f['zero_mad']=(mad==0.0)
                f['robust_z']=delta/(1.4826*mad) if mad and mad>0 else None
            if current is not None: previous[num]=current; count+=1
    history_time=time.perf_counter()-history_start
    peer_start=time.perf_counter()
    # Same closed period, region, resource, area bands, type, schedule bucket and heating source.
    peer_groups=defaultdict(list)
    for row in rows:
        office=offices.get(row['office_id'],{}); fields_bad=office_errors[row['office_id']]; f=row['features']; area=f['area_m2']
        region=office.get('region_id')
        if area is None or f['consumption_per_m2'] is None or not isinstance(region,(str,int)) or isinstance(region,bool) or fields_bad.intersection({'region_id','id'}): continue
        area_band=bisect.bisect_right((50,100,200,500,1000),area)
        schedule=office.get('work_hours_per_week'); schedule=math.floor(schedule/12) if _number(schedule) and 0<=schedule<=168 and 'work_hours_per_week' not in fields_bad else None
        typ=office.get('office_type'); heating=office.get('heating_source')
        typ=typ if isinstance(typ,str) else None; heating=heating if isinstance(heating,str) else None
        key=(row['period'],row['resource_code'],region,area_band,typ,schedule,heating)
        peer_groups[key].append((f['consumption_per_m2'],row))
    for peers in peer_groups.values():
        peers.sort(key=lambda item:item[0]); values=[p[0] for p in peers]; n=len(peers)-1
        for pos,(value,row) in enumerate(peers):
            f=row['features']; f['peer_count']=n
            if n<min_peers: continue
            def without(k): return values[k if k<pos else k+1]
            median=without(n//2) if n%2 else without(n//2-1)/2+without(n//2)/2
            mad=_peer_mad(values,value,median); f['peer_median_per_m2']=median; f['peer_mad_per_m2']=mad
            f['peer_deviation_per_m2']=value-median; f['peer_absolute_deviation_per_m2']=abs(value-median); f['peer_relative_deviation']=(value-median)/median if median>0 else None
    # A hot-water fraction requires a complete cold-water counterpart in the same month.
    for row in rows:
        if row['resource_code']=='hot_water':
            cold=rowmap.get((row['office_id'],'cold_water',row['period']))
            hot=row['features']['consumption']; c=cold['features']['consumption'] if cold else None
            row['features']['hot_water_fraction']=_ratio(hot,hot+c if hot is not None and c is not None else None)
    schema=feature_schema(); schema_map={s['name']:s for s in schema}
    for row in rows:
        f=row['features']; reasons=row['missing_reasons']; code=row['resource_code']
        for name in _FEATURES:
            if f[name] is not None and isinstance(f[name],(int,float)) and not isinstance(f[name],bool) and not math.isfinite(f[name]):
                f[name]=None; reasons[name]='non_finite_result'; continue
            if f[name] is not None: continue
            office=offices.get(row['office_id'],{}); bad=office_errors[row['office_id']]
            incomplete=row['metadata']['completeness'] not in ('complete','assumed_single_meter')
            if code not in schema_map[name]['resources']: reason='not_applicable'
            elif name in ('lag_1','lag_3','lag_12','rolling_mean_3','rolling_median_3','rolling_median_6','rolling_median_12','rolling_mad_6','rolling_mad_12','historical_median_deviation','historical_absolute_deviation','zero_mad'):
                reason='insufficient_history' if f['consumption'] is not None else 'missing_current_consumption'
            elif name=='robust_z' and f['zero_mad'] is True: reason='zero_variability'
            elif name in ('robust_z','historical_median_relative_deviation','change_1','change_12'):
                denominator=f['rolling_median_6'] if name in ('robust_z','historical_median_relative_deviation') else f['lag_1' if name=='change_1' else 'lag_12']
                reason='zero_denominator' if denominator == 0 else 'insufficient_history'
            elif name in _GROUPS['peer']: reason='insufficient_peers_or_missing_inputs'
            elif incomplete and (name=='consumption' or name.startswith('consumption_per_') or name in ('average_power_kw','consumption_to_nominal','heat_kwh_per_m2','heat_kwh_per_hdd','heat_kwh_per_m2_hdd','water_liters_per_staff','water_liters_per_visitor','water_liters_per_staff_workday','water_m3_per_m2','hot_water_fraction')):
                reason='incomplete_meters' if row['metadata']['completeness']=='incomplete' else 'unverified_meter_completeness'
            elif name in ('area_m2','consumption_per_m2','cost_per_m2','heat_kwh_per_m2','heat_kwh_per_m2_hdd','water_m3_per_m2') and f['area_m2'] is None:
                reason='unreliable_input' if 'area_sqm' in bad or 'id' in bad or office.get('area_sqm') is not None else 'missing_input'
            elif name in ('staff_count','consumption_per_staff','water_liters_per_staff','water_liters_per_staff_workday') and f['staff_count'] is None:
                reason='unreliable_input' if 'staff_count' in bad or 'id' in bad or office.get('staff_count') is not None else 'missing_input'
            elif name in ('installed_power_kw','equipment_nominal_kwh','consumption_per_installed_kw','consumption_to_nominal') and f['installed_power_kw'] is None:
                reason='unreliable_input' if row['office_id'] in equipment_errors or unknown_equipment else 'missing_input'
            elif name in ('cost_rub','cost_per_m2','cost_per_visitor') and f['cost_rub'] is None: reason='unverified_tariff_or_missing_cost'
            elif name in ('heat_kwh_per_hdd','heat_kwh_per_m2_hdd') and f['heating_degree_days']==0: reason='zero_denominator'
            elif name=='hot_water_fraction': reason='missing_counterpart_or_zero_total'
            else:
                denominators={'consumption_per_staff':f['staff_count'],'consumption_per_visitor':f['visitor_count'],
                    'consumption_per_operating_hour':f['operating_hours'],'consumption_per_working_day':f['working_days'],
                    'water_liters_per_staff':f['staff_count'],'water_liters_per_visitor':f['visitor_count'],
                    'water_liters_per_staff_workday':(f['staff_count']*f['working_days'] if f['staff_count'] is not None and f['working_days'] is not None else None),
                    'consumption_per_installed_kw':f['installed_power_kw'],'consumption_to_nominal':f['equipment_nominal_kwh'],
                    'cost_per_visitor':f['visitor_count']}
                reason='zero_denominator' if name in denominators and denominators[name]==0 else 'missing_input'
            reasons[name]=reason
    peer_time=time.perf_counter()-peer_start
    counts=Counter(r['resource_code'] for r in rows)
    availability={n:sum(r['features'][n] is not None for r in rows) for n in _FEATURES}
    return {'rows':rows,'excluded':excluded,'feature_schema':schema,
            'summary':{'input_readings':len(readings),'observations':len(rows),'excluded_items':len(excluded),'excluded_observations':sum(item['reason']=='no_usable_readings' for item in excluded),'unkeyed_readings':sum(item['reason'] in ('invalid_key','invalid_record') for item in excluded),'partial_observations':sum(row['metadata']['completeness']=='incomplete' for row in rows),'resources':dict(counts),'feature_count':len(_FEATURES),
                       'available_by_feature':availability,'history_12_available':sum(r['features']['lag_12'] is not None for r in rows),
                       'peer_available':sum(r['features']['peer_median_per_m2'] is not None for r in rows),'quality_summary':report['summary']},
            'quality_unavailable_checks':report.get('unavailable_checks',[]),
            'timings_seconds':{'quality':quality_time,'aggregation':aggregation_time,'history':history_time,'peer_and_availability':peer_time,'total':time.perf_counter()-started}}
