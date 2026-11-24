"""Test-only reproducible data quality corruptions; labels remain separate."""
from copy import deepcopy
from collections import defaultdict
import random

CODES = tuple(f'Q{i:02d}' for i in range(1,13))


def corrupt_dataset(dataset, *, corruption_seed=42, scenarios=CODES):
    if type(corruption_seed) is not int:
        raise TypeError('corruption_seed must be an integer')
    if not isinstance(scenarios,(tuple,list)) or not scenarios or len(set(scenarios)) != len(scenarios) or any(code not in CODES for code in scenarios):
        raise ValueError('scenarios must contain distinct Q01–Q12')
    if not isinstance(dataset,dict) or not isinstance(dataset.get('meter_readings'),list):
        raise ValueError('a complete dataset with readings is required')
    result=deepcopy(dataset)
    readings=result['meter_readings']
    by_meter=defaultdict(list)
    for row in readings:
        if isinstance(row,dict) and type(row.get('meter_id')) is int and isinstance(row.get('period'),str): by_meter[row['meter_id']].append(row)
    candidates=[]
    for meter, rows in by_meter.items():
        rows.sort(key=lambda r:r['period'])
        if len(rows)>=3:
            # Later months have a current demo tariff; first/last are avoided.
            candidates.append((meter,rows[-2]))
    if len(candidates)<len(scenarios):
        raise ValueError('need one distinct meter with at least three months per scenario')
    rng=random.Random(corruption_seed)
    selected_by_code={}
    available=list(candidates)
    # A zero previous month cannot establish a ratio-based scale warning.
    if 'Q12' in scenarios:
        eligible=[pair for pair in available if isinstance(by_meter[pair[0]][-3].get('consumption'),(int,float)) and not isinstance(by_meter[pair[0]][-3]['consumption'],bool) and by_meter[pair[0]][-3]['consumption']>0]
        if not eligible: raise ValueError('Q12 requires a positive preceding observation')
        selected_by_code['Q12']=rng.choice(eligible)
        available.remove(selected_by_code['Q12'])
    for code in scenarios:
        if code != 'Q12':
            chosen=rng.choice(available); available.remove(chosen); selected_by_code[code]=chosen
    next_id=max((r.get('id',0) for r in readings if type(r.get('id')) is int),default=0)+1
    unknown_meter=max(by_meter,default=0)+1_000_000
    labels=[]
    for scenario in scenarios:
        meter_id,row=selected_by_code[scenario]
        original_key={'office_id':row['office_id'],'meter_id':meter_id,'resource_code':row.get('resource_code'),'period':row['period'],'reading_id':row.get('id')}
        if scenario=='Q01': readings.remove(row)
        elif scenario in ('Q02','Q03'):
            duplicate=deepcopy(row); duplicate['id']=next_id; next_id+=1
            if scenario=='Q03': duplicate['consumption']+=1.0
            readings.append(duplicate)
        elif scenario=='Q04': row['consumption']=-1.0
        elif scenario=='Q05': row['consumption']='not-a-number'
        elif scenario=='Q06': row['period']='2026-13'
        elif scenario=='Q07': row['meter_id']=unknown_meter
        elif scenario=='Q08': row['resource_code']='gas' if row.get('resource_code')!='gas' else 'electricity'
        elif scenario=='Q09': row['reading_value']+=1000.0
        elif scenario=='Q10': row['cost_rub']+=1000.0
        elif scenario=='Q11': row['night_share_pct']=101.0
        elif scenario=='Q12':
            # Preserve cumulative consistency and tariff arithmetic: high consumption alone is a warning.
            original=row['consumption']; previous=by_meter[meter_id][-3]['consumption']; row['consumption']=round(max(100.0,original*50.0,previous*20.0),2)
            difference=round(row['consumption']-original,2)
            for later in by_meter[meter_id]:
                if later['period']>=row['period']: later['reading_value']=round(later['reading_value']+difference,2)
            for meter in result.get('meters',[]):
                if meter['id']==meter_id: meter['last_reading_value']=round(meter['last_reading_value']+difference,2)
            office=next(o for o in result['post_offices'] if o['id']==row['office_id'])
            tariff=next(t for t in result['tariffs'] if t['region_id']==office['region_id'] and t['resource_code']==row['resource_code'])
            price=tariff['price_per_unit_rub']
            if row['resource_code']=='electricity' and tariff.get('night_price_rub') is not None:
                f=row['night_share_pct']/100; price=(1-f)*price+f*tariff['night_price_rub']
            row['cost_rub']=round(row['consumption']*price,2)
        labels.append({'scenario':scenario,**original_key})
    return result,labels
