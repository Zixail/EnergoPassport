"""Explainable audit candidates, with no dependency on labels or model availability."""
from collections import defaultdict
from ml.measure_catalog import CATALOG
from ml.measure_applicability import assess_measure
from ml.multi_resource_economics import estimate_resource_scenario
from ml.economic_estimation import estimate, equipment_savings, number
from ml.feature_engineering import build_features
from ml.statistical_detector import detect_statistical_anomalies
from ml.economic_data import prepare_economic_data, annual_baseline, tariff_for_period


def _explain_facts(evidence):
    labels={'lighting_technology':'технология освещения', 'energy_saving_enabled':'режим энергосбережения',
        'work_hours_per_week':'рабочий график, часов в неделю', 'night_share_pct':'ночная доля, %',
        'heating_source':'источник отопления', 'has_weather_automation':'погодная автоматика',
        'indoor_temp_c':'температура внутри, °C', 'wall_material':'материал стен',
        'window_condition':'состояние окон', 'window_type':'тип окон',
        'has_entrance_zone':'входная зона', 'sanitary_equipment':'сантехническое оборудование, шт.',
        'hvac_condition':'состояние HVAC', 'boiler':'котельное оборудование, шт.',
        'estimated_excess_consumption':'оценка отклонения потребления',
        'scenario':'сценарий пользователя'}
    items=[]
    for item in evidence:
        field=item.get('field')
        if field in labels:
            value=item.get('value')
            items.append(labels[field] + ': ' + (str(value) if value is not None else 'неизвестно'))
    return '; '.join(items) if items else 'требуется уточнение данных'


def generate_recommendations(dataset, *, feature_result=None, statistical_predictions=None, if_predictions=None, config=None, economic_context=None):
    """Return audit recommendations. Config scenarios must be explicit, keyed by R code.

    Scenario values: quantity, old_power_kw, new_power_kw, annual_hours, tariff,
    capex, opex, optional night_tariff and night_share. Each is an assumption.
    """
    cfg=config or {}; scenarios=cfg.get('scenarios',{})
    if economic_context is not None and (not isinstance(economic_context, dict) or economic_context.get('dataset') is not dataset):
        raise ValueError('economic context must belong to the same dataset object')
    economic=prepare_economic_data(dataset) if economic_context is None else economic_context
    features=feature_result if feature_result is not None else build_features(dataset)
    stats=statistical_predictions if statistical_predictions is not None else detect_statistical_anomalies(features)
    ifs=if_predictions or []
    equipment=defaultdict(list); predictions=defaultdict(list); if_index=defaultdict(list); resources=defaultdict(set)
    for e in dataset.get('office_equipment',[]): equipment[e.get('office_id')].append(e)
    for row in features.get('rows',[]): resources[row['office_id']].add(row['resource_code'])
    for p in stats: predictions[(p.get('office_id'),p.get('resource_code'))].append(p)
    for p in ifs: if_index[(p.get('office_id'),p.get('resource_code'))].append(p)
    output=[]
    quality_errors=defaultdict(set)
    bad_equipment=set()
    bad_office_fields=defaultdict(set)
    for issue in economic['quality']['issues']:
        if issue.get('severity') != 'ERROR': continue
        if issue.get('entity_type') == 'office_equipment':
            bad_equipment.add(issue.get('entity_id'))
        if issue.get('entity_type') == 'post_offices':
            bad_office_fields[issue.get('entity_id')].add(issue.get('field'))
    reading_by_office=defaultdict(list)
    for index in economic['quality']['safe_reading_indexes']:
        reading=dataset['meter_readings'][index]
        reading_by_office[reading.get('office_id')].append(reading)
    valid_keys={(row['office_id'], row['resource_code'], row['period']) for row in features.get('rows', [])
                if row.get('features', {}).get('consumption') is not None}
    quality_errors=defaultdict(set)
    for issue in economic['quality']['issues']:
        if issue.get('severity')=='ERROR':
            issue_office=issue.get('office_id')
            if issue_office is None and issue.get('entity_type')=='post_offices':
                issue_office=issue.get('entity_id')
            if issue_office is not None:
                quality_errors[(issue_office,issue.get('resource_code'))].add(issue['issue_code'])
    for (oid,resource),issues in sorted(quality_errors.items(),key=lambda item:str(item[0])):
        output.append({'recommendation_id':f'{oid}:DATA:{resource}', 'office_id':oid,'measure_code':'data_quality_check',
            'catalog_id':None,'recommendation_type':'diagnostic','title':'Проверка качества исходных данных',
            'description':'Обнаружены критические ошибки данных; проверьте исходные показания или паспорт.',
            'target_resources':[resource] if resource else [],'applicability_status':'requires_verification',
            'evidence':[{'source':'data_quality_issue','issue_codes':sorted(issues)}], 'assumptions':[],
            'required_checks':['Исправить ошибки и повторить расчёт.'],'data_quality_status':'critical',
            'estimated_savings':None,'estimated_annual_savings_rub':None,'estimated_annual_net_savings_rub':None,
            'estimated_capex_rub':None,'payback_months':None,'payback_status':'not_applicable','priority':None,
            'limitations':['Ошибка качества не является энергетической неисправностью.']})
    for office in sorted(dataset.get('post_offices',[]), key=lambda x:str(x.get('id'))):
        oid=office['id']
        safe_office={k:v for k,v in office.items() if k not in bad_office_fields[oid]}
        safe_equipment=[e for e in equipment[oid] if e.get('id') not in bad_equipment]
        missing_checks=[]
        baseline=annual_baseline(economic,oid,'electricity',as_of_period=cfg.get('as_of_period')) if economic['last_period'] or cfg.get('as_of_period') else None
        for rid,(code,title,typ,targets,kind) in CATALOG.items():
            relevant=[p for resource in targets for p in predictions[(oid,resource)] if p.get('prediction_available') and p.get('status') in ('anomaly','suspicious')]
            relevant=[p for p in relevant if (oid,p.get('resource_code'),p.get('period')) in valid_keys]
            assessment=assess_measure(rid,safe_office,safe_equipment,relevant,reading_by_office[oid])
            status=assessment['applicability_status']
            assessment['economic_data_sufficient'] = (None if baseline is None else
                baseline['baseline_consumption'] is not None and baseline['historical_cost_rub'] is not None)
            if status=='insufficient_data':
                missing_checks.extend(assessment['required_checks'])
            if status in ('not_applicable','insufficient_data') and not cfg.get('include_applicability_matrix',False):
                continue
            checks=assessment['required_checks']
            ev=assessment['evidence']
            contexts=[p for resource in targets for p in if_index[(oid,resource)] if p.get('prediction_available') and p.get('anomaly_score') is not None]
            if contexts:
                p=contexts[-1]; ev.append({'source':'anomaly_context','resource_code':p.get('resource_code'),'period':p.get('period'),'anomaly_score':p['anomaly_score'],'interpretation':'Статистическая нетипичность, не вероятность неисправности.'})
            assumed=[]; scenario_results={}; scenario=scenarios.get(rid,{})
            if typ!='diagnostic' and status in ('applicable','requires_verification') and rid in ('R01','R02'):
                for name,params in scenario.items():
                    if name not in ('conservative','base','optimistic') or not isinstance(params,dict): continue
                    fields=('quantity','old_power_kw','new_power_kw','annual_hours')
                    if not all(number(params.get(k)) for k in fields): continue
                    physical=equipment_savings(*(params[k] for k in fields))
                    selected=tariff_for_period(economic,oid,'electricity',baseline['baseline_period']['end']) if baseline else {'tariff_status':'missing','tariff_source':None,'tariff_period':None}
                    user_tariff=params.get('tariff') is not None
                    price=params.get('tariff') if user_tariff else selected.get('day_price')
                    night=params.get('night_tariff') if user_tariff else selected.get('night_price')
                    result=estimate(physical,price,capex=params.get('capex'),opex=params.get('opex'),night_tariff=night,night_share=params.get('night_share'))
                    result.update({'tariff_source':'user_scenario' if user_tariff else selected.get('tariff_source'),
                        'tariff_status':'available' if user_tariff else selected['tariff_status'],
                        'tariff_period':None if user_tariff else selected['tariff_period'],
                        'tariff_assumptions':['Выбранный тариф сохраняется в будущем периоде.'],
                        'baseline_period':baseline['baseline_period'] if baseline else None,
                        'baseline_consumption':baseline['baseline_consumption'] if baseline else None,
                        'baseline_completeness':baseline['baseline_completeness'] if baseline else 'unavailable',
                        'data_quality_status':baseline['data_quality_status'] if baseline else 'unavailable',
                        'estimation_status':'independent_engineering_scenario',
                        'assumptions':['Параметры оборудования и часы заданы пользователем; история не подтверждает сценарий.'],
                        'limitations':['Без известной доли ночной экономии двухзонная денежная оценка недоступна.']})
                    result['unit']='kWh/year'; scenario_results[name]=result
                    ev.append({'source':'scenario_assumption','field':'scenario','value':name,
                               'period':None,'unit':None,
                               'limitations':'Параметры заданы пользователем и требуют проверки.'})
                if scenario_results: assumed=['Сценарные параметры оборудования, часов, цены и затрат предоставлены пользователем; требуется проверка.', 'Сохранение выбранного тарифа на будущий год — допущение.']
            if (rid in ('R04','R06','R07','R08','R09','R10','R11','R12')
                    and (status in ('applicable','requires_verification') or
                         (status=='insufficient_data' and cfg.get('include_applicability_matrix',False)))):
                for name,params in scenario.items():
                    if name not in ('conservative','base','optimistic') or not isinstance(params,dict):
                        continue
                    result=estimate_resource_scenario(rid,params,economic_context=economic,office_id=oid,
                                                      as_of_period=cfg.get('as_of_period'))
                    scenario_results[name]=result
                    ev.append({'source':'scenario_assumption','field':'scenario','value':name,
                               'period':None,'unit':None,
                               'limitations':'Сценарий не подтверждает применимость и требует проверки.'})
                if scenario_results:
                    assumed=['Явный инженерный сценарий; параметры и применимость требуют проверки.']
            base=scenario_results.get('base',{})
            limitations=['Оценка является сценарием, а не гарантированной экономией.', 'Причина отклонения не установлена.', 'Совместный эффект мероприятий не суммируется автоматически.', 'Вторичный тепловой эффект изменения электропотребления не рассчитан.']
            output.append({'recommendation_id':f'{oid}:{rid}','office_id':oid,'measure_code':code,'catalog_id':rid,
                'recommendation_type':typ,'title':title,'description':f'{title}. Основание: ' + _explain_facts(ev) + '. ' + ' '.join(checks) + ' Отклонение не доказывает неисправность.',
                'applicability_details':assessment,
                'target_resources':targets,'applicability_status':status,'evidence':ev,'assumptions':assumed,'required_checks':checks,
                'data_quality_status':baseline['data_quality_status'] if baseline and 'electricity' in targets else 'verification_required',
                'estimated_savings':scenario_results or None,'estimated_annual_savings_rub':base.get('annual_gross_savings_rub'),
                'estimated_annual_net_savings_rub':base.get('annual_net_savings_rub'),'estimated_capex_rub':base.get('capex_rub'),
                'payback_months':base.get('payback_months'),'payback_status':base.get('payback_status','not_applicable' if typ=='diagnostic' else 'insufficient_data'),
                'priority':None,'limitations':limitations})
        if missing_checks and not cfg.get('include_applicability_matrix',False):
            output.append({'recommendation_id':f'{oid}:DATA:passport','office_id':oid,
                'measure_code':'passport_clarification','catalog_id':None,'recommendation_type':'diagnostic',
                'title':'Уточнить характеристики паспорта',
                'description':'Недостаточно подтверждённых сведений для части мероприятий; уточните паспорт.',
                'target_resources':[],'applicability_status':'requires_verification',
                'evidence':[],'assumptions':[],'required_checks':list(dict.fromkeys(missing_checks)),
                'data_quality_status':'insufficient_data','estimated_savings':None,
                'estimated_annual_savings_rub':None,'estimated_annual_net_savings_rub':None,
                'estimated_capex_rub':None,'payback_months':None,'payback_status':'not_applicable',
                'priority':None,'limitations':['Отсутствие сведений не означает отсутствие оборудования.']})
    # Separate ordinals per recommendation type; no false common score.
    for typ in ('diagnostic','operational','investment'):
        rows=[r for r in output if r['recommendation_type']==typ]
        rows.sort(key=lambda r:(r['data_quality_status']!='critical',r['applicability_status']!='applicable',r['applicability_status']=='insufficient_data',
            r['payback_months'] is None,r['payback_months'] if r['payback_months'] is not None else 0,r['recommendation_id']))
        for i,r in enumerate(rows,1): r['priority']={'group':typ,'rank':i}
    return sorted(output,key=lambda r:(r['recommendation_type'],r['priority']['rank']))
