"""Reproducible synthetic workload, no truth used in recommendations."""
import json
import time
from collections import Counter
from pathlib import Path
from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.recommendation_engine import generate_recommendations


def run():
    result={}
    for name in ('legacy','physical','research','damaged_physical'):
        if name=='legacy': dataset=generate_dataset(42,office_count=30,months=12)
        elif name=='research': dataset,_=generate_research_dataset(202,office_count=500,months=36,end_period='2026-11',anomaly_seed=1202,anomaly_office_fraction=.2)
        else:
            dataset=generate_dataset(42,office_count=100,months=24,end_period='2026-11',consumption_model='physical')
            if name=='damaged_physical': dataset,_=corrupt_dataset(dataset,corruption_seed=42)
        start=time.perf_counter(); rows=generate_recommendations(dataset); seconds=time.perf_counter()-start
        types=Counter(x['recommendation_type'] for x in rows); statuses=Counter(x['applicability_status'] for x in rows)
        resources=Counter(resource for x in rows for resource in x['target_resources'])
        result[name]={'recommendations':len(rows),'by_type':dict(types),'by_resource':dict(resources),
            'by_applicability':dict(statuses),'with_quantitative_estimate':sum(x['estimated_savings'] is not None for x in rows),
            'payback_months':[x['payback_months'] for x in rows if x['payback_months'] is not None],
            'seconds':seconds,'note':'Target resources may overlap; no aggregate savings are computed.'}
    return result


if __name__=='__main__':
    Path('ml/RECOMMENDATION_DIAGNOSTICS.json').write_text(json.dumps(run(),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
