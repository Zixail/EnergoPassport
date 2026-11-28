"""Explicit, standalone physical savings scenarios; no tariffs or applicability inference."""
from __future__ import annotations

import math
from data.consumption_model import KWH_PER_GCAL


def _safe(value):
    if value is None or isinstance(value, (str, bool)):
        return value
    if type(value) in (int, float):
        try:
            return value if math.isfinite(value) else None
        except OverflowError:
            return None
    return None


def _validate(params, specs, units=()):
    errors, missing = [], []
    for name, (lower, upper, strict, integer, required) in specs.items():
        value = params.get(name)
        if value is None:
            if required:
                missing.append(name)
            continue
        if type(value) not in (int, float) or (integer and type(value) is not int):
            errors.append(name + ': invalid type')
            continue
        try:
            valid = math.isfinite(value)
        except OverflowError:
            valid = False
        if not valid or (lower is not None and (value <= lower if strict else value < lower)) or (upper is not None and value > upper):
            errors.append(name + ': outside allowed range')
    for name, allowed in units:
        if params.get(name) is None:
            missing.append(name)
        elif params.get(name) not in allowed:
            errors.append(name + ': unsupported value')
    return errors, missing


def _result(params, formula, resource, unit, value, *, effects=None, errors=None, missing=None,
            assumptions=None, limitations=None, partial=False):
    errors, missing = list(errors or []), list(missing or [])
    resource, unit = _safe(resource), _safe(unit)
    if value is not None:
        try:
            if not math.isfinite(value):
                errors.append('result: non-finite')
                value = None
        except (TypeError, OverflowError):
            errors.append('result: non-finite')
            value = None
    status = 'invalid_input' if errors else 'insufficient_data' if missing and not partial else 'partial' if partial else 'ok'
    if errors:
        value = None
        effects = None
    return {'status': status, 'physical_savings': value, 'resource': resource, 'unit': unit,
            'effects': effects if effects is not None else ([{'resource': resource, 'unit': unit, 'value': value, 'effect_type': 'savings'}] if resource else []),
            'parameters': {k: _safe(v) for k, v in params.items()}, 'formula': formula,
            'assumptions': assumptions or ['Явно заданный инженерный сценарий, не измеренная экономия.'],
            'limitations': limitations or [], 'reasons': errors + [name + ': missing' for name in missing]}


def _calculate(params, specs, formula, resource, unit, expression, *, units=(), eligible=None, limitations=None):
    errors, missing = _validate(params, specs, units)
    value = None
    if not errors and not missing:
        try:
            value = expression()
            if not math.isfinite(value):
                raise OverflowError
            if eligible and params.get(eligible) is not None and value > params[eligible]:
                errors.append('savings exceed eligible load')
        except (ArithmeticError, OverflowError):
            errors.append('result: non-finite')
    return _result(params, formula, resource, unit, value, errors=errors, missing=missing, limitations=limitations)


_NONNEG = (0, None, False, False, True)
_OPTIONAL = (0, None, False, False, False)
_FRACTION = (0, 1, False, False, True)
_HOURS = (0, 8784, False, False, True)
_POSITIVE = (0, None, True, False, True)
_EFF = (0, 1, True, False, True)


def weather_automation(eligible_annual_heat=None, reduction_fraction=None, *, unit='Gcal'):
    params = locals().copy()
    return _calculate(params, {'eligible_annual_heat': _NONNEG, 'reduction_fraction': _FRACTION},
        'eligible_annual_heat * reduction_fraction', 'useful_heat', unit,
        lambda: eligible_annual_heat * reduction_fraction, units=(('unit', ('Gcal','kWh')), ),
        limitations=['Нагрузка задана пользователем; неполный сезон не экстраполируется.'])


def envelope_insulation(u_old=None, u_new=None, surface_area_m2=None, hdd=None, *, eligible_heat_kwh=None, unit='kWh'):
    params = locals().copy()
    specs = {'u_old':_NONNEG, 'u_new':_NONNEG, 'surface_area_m2':_NONNEG, 'hdd':_NONNEG, 'eligible_heat_kwh':_OPTIONAL}
    return _calculate(params, specs, '(U_old - U_new) * area_m2 * HDD * 24 / 1000',
        'useful_heat', unit, lambda: (u_old-u_new)*surface_area_m2*hdd*24/1000,
        units=(('unit',('kWh',)),), eligible='eligible_heat_kwh',
        limitations=['Стационарная оценка теплопередачи; мостики холода, инфильтрация и теплопритоки не учитываются.'])


def window_replacement(u_old=None, u_new=None, window_area_m2=None, hdd=None, *, eligible_heat_kwh=None, unit='kWh'):
    params = locals().copy()
    specs = {'u_old':_NONNEG, 'u_new':_NONNEG, 'window_area_m2':_NONNEG, 'hdd':_NONNEG, 'eligible_heat_kwh':_OPTIONAL}
    return _calculate(params, specs, '(U_old - U_new) * window_area_m2 * HDD * 24 / 1000',
        'useful_heat', unit, lambda: (u_old-u_new)*window_area_m2*hdd*24/1000,
        units=(('unit',('kWh',)),), eligible='eligible_heat_kwh',
        limitations=['Инфильтрация не учитывается; не суммировать автоматически с утеплением.'])


def thermal_curtain(eligible_infiltration_heat_kwh=None, reduction_fraction=None, power_kw=None,
                    annual_operating_hours=None, *, unit='kWh'):
    params = locals().copy()
    specs = {'eligible_infiltration_heat_kwh':_NONNEG, 'reduction_fraction':_FRACTION,
             'power_kw':_NONNEG, 'annual_operating_hours':_HOURS}
    errors, missing = _validate(params, specs, (('unit',('kWh',)),))
    heat = electric = None
    if not errors:
        try:
            if eligible_infiltration_heat_kwh is not None and reduction_fraction is not None:
                heat = eligible_infiltration_heat_kwh * reduction_fraction
            if power_kw is not None and annual_operating_hours is not None:
                electric = power_kw * annual_operating_hours
            if any(v is not None and not math.isfinite(v) for v in (heat, electric)):
                raise OverflowError
        except (ArithmeticError, OverflowError):
            errors.append('result: non-finite')
    effects = [{'resource':'useful_heat','unit':'kWh','value':heat,'effect_type':'avoided_heat_loss'},
               {'resource':'electricity','unit':'kWh','value':electric,'effect_type':'additional_consumption'}]
    return _result(params, 'heat = eligible * fraction; electricity = power * hours', None, None, None,
                   effects=effects, errors=errors, missing=missing, partial=bool(missing and (heat is not None or electric is not None)),
                   limitations=['Тепло и электричество не складываются; общий эффект требует обоих компонентов.'])


def leakage_repair(leakage_l_hour=None, leakage_hours_per_year=None, *, resource=None, eligible_water_m3=None, unit='m3'):
    params=locals().copy()
    return _calculate(params, {'leakage_l_hour':_NONNEG, 'leakage_hours_per_year':_HOURS, 'eligible_water_m3':_OPTIONAL},
        'leakage_l_hour * leakage_hours_per_year / 1000', resource, unit,
        lambda: leakage_l_hour*leakage_hours_per_year/1000,
        units=(('unit',('m3',)), ('resource',('cold_water','hot_water'))), eligible='eligible_water_m3',
        limitations=['Интенсивность и длительность заданы сценарием, месячное отклонение не подтверждает утечку.'])


def water_saving_fixtures(quantity=None, old_flow_l_min=None, new_flow_l_min=None, usage_minutes_per_year=None,
                          *, resource=None, cold_fraction=None, hot_fraction=None, eligible_water_m3=None, unit='m3'):
    params=locals().copy()
    specs={'quantity':(0,None,False,True,True), 'old_flow_l_min':_NONNEG, 'new_flow_l_min':_NONNEG,
           'usage_minutes_per_year':(0,527040,False,False,True), 'cold_fraction':(0,1,False,False,False),
           'hot_fraction':(0,1,False,False,False), 'eligible_water_m3':_OPTIONAL}
    errors, missing=_validate(params,specs,(('unit',('m3',)),('resource',('cold_water','hot_water','mixed'))))
    if resource == 'mixed':
        missing += [k for k in ('cold_fraction','hot_fraction') if params[k] is None]
        if cold_fraction is not None and hot_fraction is not None and not errors and not math.isclose(cold_fraction+hot_fraction,1,rel_tol=0,abs_tol=1e-9):
            errors.append('fractions must sum to one')
    elif cold_fraction is not None or hot_fraction is not None:
        errors.append('fractions require mixed resource')
    total=None
    # Calculate the physical total independently of an unknown mixed distribution.
    prerequisites=('quantity','old_flow_l_min','new_flow_l_min','usage_minutes_per_year')
    if not errors and all(params[k] is not None for k in prerequisites):
        try:
            total=quantity*(old_flow_l_min-new_flow_l_min)*usage_minutes_per_year/1000
            if not math.isfinite(total): raise OverflowError
            if eligible_water_m3 is not None and total > eligible_water_m3: errors.append('savings exceed eligible load')
        except (ArithmeticError,OverflowError):
            errors.append('result: non-finite')
    if resource=='mixed':
        effects=[{'resource':'cold_water','unit':'m3','value':total*cold_fraction if total is not None and cold_fraction is not None and hot_fraction is not None else None,'effect_type':'savings'},
                 {'resource':'hot_water','unit':'m3','value':total*hot_fraction if total is not None and cold_fraction is not None and hot_fraction is not None else None,'effect_type':'savings'}]
    else:
        effects=[{'resource':resource,'unit':'m3','value':total,'effect_type':'savings'}]
    return _result(params,'quantity * (old_flow - new_flow) * minutes_per_device / 1000',
                   resource,unit,total,effects=effects,errors=errors,missing=missing,
                   partial=bool(missing and total is not None),
                   limitations=['Время относится к одному прибору; смешанное водоснабжение требует явных долей.'])


def hvac_fraction(eligible_hvac_consumption_kwh=None, reduction_fraction=None, *, unit='kWh'):
    params=locals().copy()
    return _calculate(params,{'eligible_hvac_consumption_kwh':_NONNEG,'reduction_fraction':_FRACTION},
        'eligible_hvac_consumption_kwh * reduction_fraction','electricity',unit,
        lambda: eligible_hvac_consumption_kwh*reduction_fraction,units=(('unit',('kWh',)),),
        limitations=['Нагрузка HVAC задаётся явно; сезонное отклонение не доказывает неисправность.'])


def hvac_power(old_average_power_kw=None, new_average_power_kw=None, annual_operating_hours=None, *,
               eligible_hvac_consumption_kwh=None, unit='kWh'):
    params=locals().copy()
    return _calculate(params,{'old_average_power_kw':_NONNEG,'new_average_power_kw':_NONNEG,
        'annual_operating_hours':_HOURS,'eligible_hvac_consumption_kwh':_OPTIONAL},
        '(old_average_power_kw - new_average_power_kw) * annual_operating_hours',
        'electricity',unit,lambda:(old_average_power_kw-new_average_power_kw)*annual_operating_hours,
        units=(('unit',('kWh',)),),eligible='eligible_hvac_consumption_kwh',
        limitations=['Мощности и часы относятся к одной и той же применимой нагрузке.'])


def boiler_efficiency(baseline_gas_m3=None, old_efficiency=None, new_efficiency=None, *, unit='m3'):
    params=locals().copy()
    return _calculate(params,{'baseline_gas_m3':_NONNEG,'old_efficiency':_EFF,'new_efficiency':_EFF},
        'baseline_gas_m3 * (1 - old_efficiency / new_efficiency)','gas',unit,
        lambda:baseline_gas_m3*(1-old_efficiency/new_efficiency),units=(('unit',('m3',)),),
        limitations=['Полезная тепловая нагрузка и база теплоты сгорания одинаковы.'])


def gcal_to_kwh(value=None):
    params={'value':value}
    return _calculate(params,{'value':(None,None,False,False,True)},
        'value * KWH_PER_GCAL','useful_heat','kWh',lambda:value*KWH_PER_GCAL,
        limitations=['Приближённое преобразование единиц; 1 Гкал = 1162.22 кВт·ч.'])


def kwh_to_gcal(value=None):
    params={'value':value}
    return _calculate(params,{'value':(None,None,False,False,True)},
        'value / KWH_PER_GCAL','useful_heat','Gcal',lambda:value/KWH_PER_GCAL,
        limitations=['Приближённое преобразование единиц; 1 Гкал = 1162.22 кВт·ч.'])


def convert_useful_heat(useful_heat_kwh=None, *, heating_source=None, efficiency=None, cop=None,
                        gas_heating_value_kwh_m3=None, eligible_useful_heat_kwh=None, unit='kWh'):
    params=locals().copy()
    specs={'useful_heat_kwh':(None,None,False,False,True),
           'efficiency':(0,1,True,False,False),'cop':(0,None,True,False,False),
           'gas_heating_value_kwh_m3':(0,None,True,False,False), 'eligible_useful_heat_kwh':_OPTIONAL}
    errors,missing=_validate(params,specs,(('unit',('kWh',)),))
    if (not errors and useful_heat_kwh is not None and eligible_useful_heat_kwh is not None
            and useful_heat_kwh > eligible_useful_heat_kwh):
        errors.append('savings exceed eligible load')
    source=heating_source
    if source not in (None,'unknown','electricity','gas','district_heat'):
        errors.append('heating_source: unsupported')
    if source=='electricity':
        if efficiency is not None and cop is not None: errors.append('choose efficiency or COP')
        if efficiency is None and cop is None: missing.append('efficiency_or_cop')
        if gas_heating_value_kwh_m3 is not None: errors.append('gas heating value requires gas source')
    elif source=='gas':
        if cop is not None: errors.append('COP requires electricity source')
        if efficiency is None: missing.append('efficiency')
        if gas_heating_value_kwh_m3 is None: missing.append('gas_heating_value_kwh_m3')
    elif any(x is not None for x in (efficiency,cop,gas_heating_value_kwh_m3)):
        errors.append('conversion parameters do not match heating source')
    if source in (None,'unknown'): missing.append('heating_source')
    purchased=None
    if not errors and not missing:
        try:
            if source=='electricity': purchased=useful_heat_kwh/(cop if cop is not None else efficiency)
            elif source=='gas': purchased=useful_heat_kwh/(efficiency*gas_heating_value_kwh_m3)
            elif source=='district_heat': purchased=useful_heat_kwh/KWH_PER_GCAL
            if purchased is not None and not math.isfinite(purchased): raise OverflowError
        except (ArithmeticError,OverflowError): errors.append('result: non-finite')
    source_key = source if isinstance(source, str) else None
    purchased_resource={'electricity':'electricity','gas':'gas','district_heat':'heat'}.get(source_key)
    purchased_unit={'electricity':'kWh','gas':'m3','district_heat':'Gcal'}.get(source_key)
    effects=[{'resource':'useful_heat','unit':'kWh','value':useful_heat_kwh if not errors else None,'effect_type':'savings'},
             {'resource':purchased_resource,'unit':purchased_unit,'value':purchased,'effect_type':'purchased_resource_savings'}]
    return _result(params,'electricity = useful_heat / COP; gas = useful_heat / (efficiency * heating_value); district = useful_heat / 1162.22',
        'useful_heat','kWh',useful_heat_kwh if not errors else None,effects=effects,errors=errors,missing=missing,
        partial=bool(missing and not errors and useful_heat_kwh is not None),
        limitations=['КПД/COP и теплота сгорания постоянны в рамках сценария; ресурсы не суммируются.'])
