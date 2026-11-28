"""Data-quality-aware monthly baselines and effective tariff lookup."""
from collections import defaultdict
from datetime import date
from ml.data_quality import validate_dataset, UNITS
from ml.feature_engineering import build_features
from ml.periods import month_number
from ml.economic_estimation import number


def _period(n):
    return f'{n//12:04d}-{n%12+1:02d}'


def prepare_economic_data(dataset, *, quality_report=None, feature_result=None):
    """Reuse reports only for the same unchanged dataset; provenance is caller's duty."""
    quality = (validate_dataset(dataset, config={'deduplicate_identical': True})
               if quality_report is None else quality_report)
    reading_count = len(dataset.get('meter_readings') or [])
    if (not isinstance(quality, dict)
            or quality.get('summary', {}).get('checked_readings') != reading_count
            or not all(k in quality for k in ('safe_reading_indexes', 'quarantine_reading_indexes', 'issues'))):
        raise ValueError('quality report does not match dataset structure')
    safe = quality['safe_reading_indexes']
    quarantined = quality['quarantine_reading_indexes']
    if (not isinstance(safe, list) or not isinstance(quarantined, list)
            or any(type(i) is not int or i < 0 or i >= reading_count for i in safe + quarantined)
            or set(safe) & set(quarantined)):
        raise ValueError('invalid quality report indexes')
    features = (build_features(dataset, quality_report=quality)
                if feature_result is None else feature_result)
    if (not isinstance(features, dict) or not isinstance(features.get('rows'), list)
            or not isinstance(features.get('excluded'), list)
            or features.get('summary', {}).get('input_readings') != reading_count
            or features.get('summary', {}).get('quality_summary') != quality['summary']):
        raise ValueError('feature result does not match quality report or dataset structure')
    rows={(r['office_id'],r['resource_code'],r['period']):r for r in features['rows']}
    excluded={(r['office_id'],r['resource_code'],r['period']) for r in features['excluded'] if r.get('reason')=='no_usable_readings'}
    periods=[month_number(r['period']) for r in features['rows'] if r['features'].get('consumption') is not None]
    offices={o['id']:o for o in dataset.get('post_offices',[]) if isinstance(o,dict) and 'id' in o}
    readings=defaultdict(list)
    for i in quality['safe_reading_indexes']:
        r=dataset['meter_readings'][i]
        readings[(r.get('office_id'),r.get('resource_code'),r.get('period'))].append(r)
    tariff_errors={x.get('entity_id') for x in quality['issues'] if x.get('severity')=='ERROR' and x.get('entity_type')=='tariffs'}
    tariffs=defaultdict(list)
    for tariff in dataset.get('tariffs',[]) or []:
        if isinstance(tariff,dict): tariffs[(tariff.get('region_id'),tariff.get('resource_code'))].append(tariff)
    return {'dataset':dataset,'quality':quality,'rows':rows,'excluded':excluded,'offices':offices,
            'readings':readings,'tariffs':tariffs,'tariff_errors':tariff_errors,'last_period':_period(max(periods)) if periods else None}


def tariff_for_period(context, office_id, resource_code, period):
    """Select whole-month effective tariff; equal starts and overlapping explicit intervals conflict."""
    n=month_number(period)
    if n is None: raise ValueError('invalid period')
    office=context['offices'].get(office_id,{})
    region=office.get('region_id')
    if region is None: return {'tariff_status':'missing','tariff_source':None,'tariff_period':None}
    candidates=[]
    for t in context['tariffs'].get((region,resource_code),[]):
        try:
            start=date.fromisoformat(t['valid_from']); end=date.fromisoformat(t['valid_to']) if t.get('valid_to') else None
        except (KeyError,TypeError,ValueError):
            return {'tariff_status':'invalid','tariff_source':None,'tariff_period':None}
        start_n=month_number(start.strftime('%Y-%m')); end_n=month_number(end.strftime('%Y-%m')) if end else None
        if start_n<=n and (end_n is None or n<=end_n):
            invalid=(t.get('id') in context['tariff_errors'] or not number(t.get('price_per_unit_rub')) or t['price_per_unit_rub']<0
                     or (t.get('night_price_rub') is not None and (not number(t['night_price_rub']) or t['night_price_rub']<0))
                     or (t.get('unit') is not None and t['unit'] != UNITS.get(resource_code)))
            candidates.append((start_n,end,t,invalid,start.day))
    if not candidates: return {'tariff_status':'missing','tariff_source':None,'tariff_period':None}
    candidates.sort(key=lambda x:x[0],reverse=True)
    latest=candidates[0]
    if sum(x[0]==latest[0] for x in candidates)>1 or any(x[1] is not None for x in candidates[1:]):
        return {'tariff_status':'conflict','tariff_source':None,'tariff_period':None}
    if latest[3]: return {'tariff_status':'invalid','tariff_source':None,'tariff_period':None}
    if latest[4]!=1 and latest[0]==n: return {'tariff_status':'partial_period','tariff_source':None,'tariff_period':None}
    if latest[1] is not None:
        import calendar
        if latest[1].day != calendar.monthrange(latest[1].year,latest[1].month)[1] and month_number(latest[1].strftime('%Y-%m'))==n:
            return {'tariff_status':'partial_period','tariff_source':None,'tariff_period':None}
    t=latest[2]
    return {'tariff_status':'available','tariff_source':'dataset','tariff_period':{'valid_from':t['valid_from'],'valid_to':t.get('valid_to')},
            'tariff_id':t.get('id'),'day_price':t['price_per_unit_rub'],'night_price':t.get('night_price_rub'),'unit':UNITS.get(resource_code)}


def annual_baseline(context, office_id, resource_code, *, as_of_period=None):
    end=as_of_period or context['last_period']; n=month_number(end)
    if n is None: raise ValueError('no valid as_of_period')
    months=[_period(x) for x in range(n-11,n+1)]
    if n-11 < 12: raise ValueError('period too early')
    available=[]; missing=[]; incomplete=[]; tariff_statuses=[]; costs=[]
    for period in months:
        row=context['rows'].get((office_id,resource_code,period))
        if row is None:
            (incomplete if (office_id,resource_code,period) in context['excluded'] else missing).append(period); continue
        consumption=row['features'].get('consumption')
        if consumption is None: incomplete.append(period); continue
        available.append(consumption)
        tariff=tariff_for_period(context,office_id,resource_code,period); tariff_statuses.append(tariff['tariff_status'])
        if tariff['tariff_status']!='available': continue
        price=tariff['day_price']; night=tariff['night_price']
        if resource_code=='electricity' and night is not None:
            members=context['readings'].get((office_id,resource_code,period),[])
            if not members or any(not number(r.get('night_share_pct')) or not 0<=r['night_share_pct']<=100 for r in members): continue
            cost=sum(r['consumption']*(price*(1-r['night_share_pct']/100)+night*r['night_share_pct']/100) for r in members)
        else: cost=consumption*price
        costs.append(cost)
    complete=len(available)==12
    return {'office_id':office_id,'resource_code':resource_code,'baseline_period':{'start':months[0],'end':end},
            'expected_months':12,'valid_months':len(available),'missing_months':missing,'incomplete_months':incomplete,
            'available_consumption':sum(available) if available else None,'baseline_consumption':sum(available) if complete else None,
            'baseline_completeness':'complete' if complete else 'incomplete','unit':UNITS.get(resource_code),
            'historical_cost_rub':sum(costs) if complete and len(costs)==12 else None,'available_historical_cost_rub':sum(costs) if costs else None,
            'tariff_months':dict((s,tariff_statuses.count(s)) for s in set(tariff_statuses)),
            'data_quality_status':'complete' if complete else 'requires_review','limitations':['Частичная история не экстраполируется.']}
