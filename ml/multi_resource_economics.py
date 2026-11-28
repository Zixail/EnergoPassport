"""Price explicit physical scenarios using the existing tariff and payback functions."""
import inspect
import json
import math
from copy import deepcopy
from ml import resource_savings as physical_models
from ml.economic_data import annual_baseline, tariff_for_period
from ml.economic_estimation import estimate, number, payback

_MODELS = {
    'R04': physical_models.weather_automation, 'R06': physical_models.envelope_insulation,
    'R07': physical_models.window_replacement, 'R08': physical_models.thermal_curtain,
    'R09': physical_models.leakage_repair, 'R10': physical_models.water_saving_fixtures,
    'R12': physical_models.boiler_efficiency,
}
_UNITS = {'heat': 'Гкал', 'electricity': 'кВт·ч', 'gas': 'м³', 'cold_water': 'м³', 'hot_water': 'м³'}
_PHYSICAL_UNITS = {'heat':'Gcal','electricity':'kWh','gas':'m3','cold_water':'m3','hot_water':'m3'}


def estimate_resource_scenario(measure_id, scenario, *, economic_context, office_id, as_of_period=None):
    """Evaluate one explicit scenario; a result does not establish applicability."""
    if not isinstance(scenario, dict) or not isinstance(scenario.get('physical'), dict):
        raise ValueError('scenario must contain physical parameters')
    try:
        json.dumps(scenario, allow_nan=False)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('scenario must be finite JSON') from exc
    capex=scenario.get('capex'); opex=scenario.get('opex')
    for value in (capex,opex):
        if value is not None and not number(value): raise ValueError('invalid economic parameter')
    if capex is not None and capex<0: raise ValueError('negative capex')
    params=deepcopy(scenario['physical'])
    if measure_id=='R11':
        mode=params.pop('model', None)
        if mode not in ('fraction','power'): raise ValueError('R11 requires fraction or power model')
        model=physical_models.hvac_fraction if mode=='fraction' else physical_models.hvac_power
    else:
        model=_MODELS.get(measure_id)
        if model is None: raise ValueError('unsupported measure')
    if measure_id=='R09' and scenario.get('action') != 'leak_repair':
        raise ValueError('leak_repair action must be explicit')
    unknown=set(params)-set(inspect.signature(model).parameters)
    if unknown: raise ValueError('unknown physical parameters')
    source=scenario.get('load_source','scenario')
    if source not in ('scenario','history'): raise ValueError('invalid load source')
    baselines={}
    period=as_of_period or economic_context['last_period']
    if source=='history':
        heat_sources={'district_heat':('heat','district_heat'),'central_tso':('heat','district_heat'),
                      'electricity':('electricity','electricity'),'electric_heating':('electricity','electricity'),
                      'gas':('gas','gas'),'own_gas_boiler':('gas','gas')}
        mapping={'R11':('electricity','eligible_hvac_consumption_kwh'),
                 'R12':('gas','baseline_gas_m3')}
        if measure_id=='R04':
            source_name=scenario.get('heating_source')
            entry=heat_sources.get(source_name) if isinstance(source_name,str) else None
            resource=entry[0] if entry else None
            key='eligible_annual_heat'
        elif measure_id in mapping:
            resource,key=mapping[measure_id]
        else:
            resource=key=None
        def unavailable(reason):
            return {'estimation_status':'unavailable','reasons':[reason], 'parameters':deepcopy(scenario),
                    'effects':[], 'annual_gross_savings_rub':None, 'annual_net_savings_rub':None,
                    'additional_annual_opex_rub':opex,'capex_rub':capex,
                    'payback_months':None,'payback_status':'insufficient_data','baselines':baselines,
                    'assumptions':['Историческая нагрузка требует полной базы и подтверждения применимой части.'],
                    'limitations':['Частичная история не экстраполируется.']}
        if resource is None:
            return unavailable('Историческая нагрузка или источник для этой модели не поддерживаются.')
        baseline=annual_baseline(economic_context,office_id,resource,as_of_period=period) if period else None
        baselines[resource]=baseline
        if not baseline or baseline['baseline_consumption'] is None:
            return unavailable('Неполная годовая история применимого ресурса.')
        eligible=params.get(key)
        if not number(eligible) or eligible < 0:
            raise ValueError('explicit eligible load is required')
        if measure_id=='R04':
            unit=params.get('unit','Gcal')
            if unit not in ('Gcal','kWh'): raise ValueError('invalid heat unit')
            useful=eligible*physical_models.KWH_PER_GCAL if unit=='Gcal' else eligible
            conversion=scenario.get('heating_conversion') or {}
            if not isinstance(conversion,dict): raise ValueError('invalid heating conversion')
            converted=physical_models.convert_useful_heat(useful,heating_source=entry[1],**conversion)
            if converted['status']!='ok':
                return unavailable('Невозможно подтвердить применимую нагрузку по источнику отопления.')
            eligible=converted['effects'][1]['value']
        if eligible > baseline['baseline_consumption'] + 1e-9:
            raise ValueError('eligible load exceeds confirmed baseline')
    result=model(**params)
    effects=[]
    conversion_reasons=[]
    for item in result['effects']:
        effect={'resource_code':item.get('resource'), 'physical_value':item.get('value'),
                'unit':item.get('unit'), 'direction':item.get('effect_type'),
                'parameter_source':'user_scenario', 'tariff':None,'tariff_status':'not_applicable',
                'monetary_effect_rub':None, 'limitations':list(result['limitations'])}
        if effect['direction']=='additional_consumption' and effect['physical_value'] is not None:
            effect['physical_value']=-effect['physical_value']
        effects.append(effect)

    if measure_id in ('R04','R06','R07','R08'):
        heat=next((e for e in effects if e['resource_code']=='useful_heat'),None)
        heat_value=heat['physical_value'] if heat else None
        if heat_value is not None and heat['unit']=='Gcal':
            heat_value=physical_models.gcal_to_kwh(heat_value)['physical_savings']
        conversion=scenario.get('heating_conversion') or {}
        if not isinstance(conversion,dict): raise ValueError('invalid heating conversion')
        source_name=scenario.get('heating_source')
        if isinstance(source_name,str):
            source_name={'central_tso':'district_heat','electric_heating':'electricity',
                         'own_gas_boiler':'gas'}.get(source_name,source_name)
        converted=physical_models.convert_useful_heat(heat_value,heating_source=source_name,**conversion)
        conversion_reasons=list(converted['reasons'])
        p=(converted['effects'][1] if len(converted['effects'])>1
           else {'resource':None,'value':None,'unit':None})
        effects.append({'resource_code':p['resource'],'physical_value':p['value'],'unit':p['unit'],
                        'direction':'purchased_resource_savings','parameter_source':'user_scenario',
                        'tariff':None,'tariff_status':'unavailable','monetary_effect_rub':None,
                        'limitations':list(converted['limitations'])+list(converted['reasons'])})
    tariffs=scenario.get('tariffs',{})
    shares=scenario.get('night_shares',{})
    if not isinstance(tariffs,dict) or not isinstance(shares,dict): raise ValueError('invalid tariffs or shares')
    if set(tariffs)-set(_UNITS) or set(shares)-set(_UNITS): raise ValueError('unknown tariff resource')
    for key,value in shares.items():
        if not number(value) or not 0<=value<=1: raise ValueError('invalid night share')
    reasons=list(result['reasons']) + conversion_reasons
    monetary=[]
    for effect in effects:
        resource=effect['resource_code']; value=effect['physical_value']
        if resource=='useful_heat':
            effect['tariff_status']='not_applicable'
            continue
        if resource is None:
            effect['tariff_status']='missing_resource'; reasons.append('Источник или преобразование отопления недоступны.')
            monetary.append(None); continue
        if resource not in _UNITS or effect['unit'] != _PHYSICAL_UNITS[resource]:
            effect['tariff_status']='invalid_unit'; reasons.append('Несовместимые единицы ресурса.')
            monetary.append(None); continue
        override=tariffs.get(resource)
        if override is not None:
            if not isinstance(override,dict) or set(override)-{'day_price','night_price','unit'}:
                raise ValueError('invalid scenario tariff')
            if override.get('unit') != _UNITS[resource]: raise ValueError('tariff unit mismatch')
            day=override.get('day_price'); night=override.get('night_price')
            if not number(day) or day<0 or (night is not None and (not number(night) or night<0)):
                raise ValueError('invalid scenario tariff price')
            selected={'tariff_status':'available','tariff_source':'user_scenario','tariff_period':None,
                      'day_price':day,'night_price':night,'unit':override['unit']}
        elif period:
            selected=tariff_for_period(economic_context,office_id,resource,period)
        else:
            selected={'tariff_status':'missing','tariff_source':None,'tariff_period':None}
        effect['tariff_status']=selected['tariff_status']; effect['tariff']=selected
        if value is None or selected['tariff_status']!='available':
            monetary.append(None); reasons.append('Нет физического эффекта или тарифа: '+resource); continue
        day=selected['day_price']; night=selected.get('night_price'); share=shares.get(resource)
        if night is not None and night==day and share is None:
            night=None
        estimate_result=estimate(abs(value),day,night_tariff=night,night_share=share if night is not None else None)
        amount=estimate_result['annual_gross_savings_rub']
        if amount is None:
            monetary.append(None); reasons.append('Неизвестна ночная доля эффекта: '+resource); continue
        signed=amount if value>=0 else -amount
        if not math.isfinite(signed): raise ValueError('non-finite monetary effect')
        effect['monetary_effect_rub']=signed; monetary.append(signed)
    if opex is None: reasons.append('Неизвестны дополнительные эксплуатационные расходы.')
    if capex is None: reasons.append('Неизвестны капитальные затраты.')
    priced=[x for x in monetary if x is not None]
    known_gross=sum(x for x in priced if x>=0) if priced else None
    known_cost=-sum(x for x in priced if x<0) if priced else None
    complete=bool(monetary) and all(x is not None for x in monetary) and result['status']=='ok'
    gross=known_gross if complete else None
    additional=known_cost if complete else None
    net=(gross-additional-opex) if complete and opex is not None else None
    if net is not None and not math.isfinite(net): raise ValueError('non-finite net savings')
    months,payback_status=payback(capex,net)
    return {'estimation_status':'estimated' if complete and opex is not None else 'partial',
            'physical_status':result['status'], 'physical_model':result, 'effects':effects,
            'known_gross_savings_rub':known_gross, 'known_additional_energy_costs_rub':known_cost,
            'annual_gross_savings_rub':gross, 'additional_energy_costs_rub':additional,
            'annual_net_savings_rub':net, 'additional_annual_opex_rub':opex, 'capex_rub':capex,
            'payback_months':months, 'payback_status':payback_status, 'reasons':reasons,
            'parameters':deepcopy(scenario), 'baselines':baselines,
            'assumptions':['Инженерный сценарий пользователя; выбранный тариф предполагается неизменным.'],
            'limitations':['Сценарий не подтверждает применимость или измеренную экономию.',
                           'Эффекты разных мероприятий автоматически не суммируются.',
                           'Тариф ГВС может включать нагрев; повторно он не добавляется.',
                           'OPEX не включает стоимость энергии, учтённую в ресурсных эффектах.']}
