"""Reproducible baseline and tariff integrity audit."""
from collections import Counter
import json
from pathlib import Path
import time
from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.economic_data import prepare_economic_data, annual_baseline
from ml.economic_estimation import equipment_savings, estimate


def run():
    report={}
    for name in ('legacy','physical','research','damaged_physical'):
        if name=='legacy': dataset=generate_dataset(42,office_count=30,months=12)
        elif name=='research': dataset,_=generate_research_dataset(202,office_count=500,months=36,end_period='2026-11',anomaly_seed=1202,anomaly_office_fraction=.2)
        else:
            dataset=generate_dataset(42,office_count=100,months=24,end_period='2026-11',consumption_model='physical')
            if name=='damaged_physical': dataset,_=corrupt_dataset(dataset,corruption_seed=42)
        start=time.perf_counter(); ctx=prepare_economic_data(dataset)
        keys={(r['office_id'],r['resource_code']) for r in ctx['rows'].values()} | {(o,r) for o,r,p in ctx['excluded']}
        baselines=[annual_baseline(ctx,o,r) for o,r in keys]
        tariff=Counter()
        for b in baselines: tariff.update(b['tariff_months'])
        report[name]={'pairs':len(baselines),'complete':sum(x['baseline_completeness']=='complete' for x in baselines),
            'incomplete':sum(x['baseline_completeness']!='complete' for x in baselines),'tariff_months':dict(tariff),
            'quarantined_readings':ctx['quality']['summary']['quarantined_readings'],
            'blocked_historical_cost':sum(x['historical_cost_rub'] is None for x in baselines),
            'seconds':time.perf_counter()-start}
    led=estimate(equipment_savings(10,.1,.04,2000),6,capex=18000,opex=0)
    it=estimate(equipment_savings(10,.08,.02,1000),6,capex=3000,opex=0)
    report['scenarios']={'LED':led,'IT_sleep':it,'note':'Пользовательские сценарии, не измеренная экономия.'}
    return report


if __name__=='__main__':
    Path('ml/ECONOMIC_DATA_DIAGNOSTICS.json').write_text(json.dumps(run(),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
