"""Run synthetic quality diagnostics without sharing energy ground truth with validation."""
from collections import Counter
import json
import sys
import time
from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.data_quality import validate_dataset


def run(name,dataset,truth=None,corrupt=None):
    start=time.perf_counter(); report=validate_dataset(dataset); elapsed=time.perf_counter()-start
    print(json.dumps({'name':name,'seconds':round(elapsed,3),'summary':report['summary'],'unavailable':report['unavailable_checks']},ensure_ascii=False))
    if truth is not None:
        positive={i for i,row in enumerate(truth['observations']) if row['is_anomaly']}
        quarantine=set(report['quarantine_reading_indexes']); warning=set(report['warning_reading_indexes'])
        reasons=Counter(i['issue_code'] for i in report['issues'] if i.get('record_index') in positive and i['severity'] in ('ERROR','WARNING'))
        print('ENERGY',json.dumps({'positive':len(positive),'error':len(positive&quarantine),'warning':len(positive&warning),'reasons':dict(reasons)},ensure_ascii=False))
    if corrupt is not None:
        codes={'Q01':'MISSING_MONTH','Q02':'IDENTICAL_DUPLICATE','Q03':'CONFLICTING_DUPLICATE','Q04':'OUT_OF_RANGE','Q05':'INVALID_NUMBER','Q06':'INVALID_PERIOD','Q07':'UNKNOWN_METER','Q08':'METER_RESOURCE_MISMATCH','Q09':'READING_DELTA_MISMATCH','Q10':'COST_MISMATCH','Q11':'OUT_OF_RANGE','Q12':'CONSUMPTION_SPIKE'}
        found={}
        for label in corrupt:
            found[label['scenario']]=any(item['issue_code']==codes[label['scenario']] and (item.get('meter_id')==label['meter_id'] and item.get('period')==label['period'] if label['scenario']=='Q01' else item.get('entity_id')==label['reading_id']) for item in report['issues'])
        print('CORRUPTIONS',json.dumps(found,sort_keys=True))


def main():
    if hasattr(sys.stdout,'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    legacy=generate_dataset(42,office_count=30,months=12)
    run('legacy_30x12',legacy)
    physical=generate_dataset(42,office_count=100,months=24,consumption_model='physical')
    run('physical_100x24',physical)
    research,truth=generate_research_dataset(42,office_count=500,months=36,end_period='2026-11',anomaly_seed=2026,anomaly_office_fraction=.15)
    run('research_500x36',research,truth=truth)
    damaged,labels=corrupt_dataset(physical,corruption_seed=42)
    run('damaged_100x24',damaged,corrupt=labels)
    physical1000=generate_dataset(42,office_count=1000,months=36,consumption_model='physical')
    run('physical_1000x36',physical1000)

if __name__=='__main__': main()
