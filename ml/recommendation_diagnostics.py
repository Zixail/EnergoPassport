"""Compare current recommendations with the committed pre-06C implementation."""
import json
import statistics
import subprocess
import time
import types
from collections import Counter
from pathlib import Path
from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.data_quality import validate_dataset
from ml.feature_engineering import build_features
from ml.economic_data import prepare_economic_data
from ml.statistical_detector import detect_statistical_anomalies
from ml.recommendation_engine import generate_recommendations

BASELINE_COMMIT = '70c8be2'


def old_engine():
    source = subprocess.check_output(['git','show',BASELINE_COMMIT+':ml/recommendation_engine.py'])
    mod = types.ModuleType('recommendation_baseline')
    exec(compile(source, 'baseline_recommendation_engine.py', 'exec'), mod.__dict__)
    return mod.generate_recommendations


def summarize(rows, offices, seconds):
    counts=Counter(row['office_id'] for row in rows)
    per_office=[counts[o['id']] for o in offices]
    return {'total':len(rows),'mean_per_office':statistics.mean(per_office) if per_office else 0,
            'median_per_office':statistics.median(per_office) if per_office else 0,
            'max_per_office':max(per_office,default=0),
            'by_measure':dict(sorted(Counter(r['measure_code'] for r in rows).items())),
            'by_applicability':dict(sorted(Counter(r['applicability_status'] for r in rows).items())),
            'clarification_requests':sum(r['measure_code']=='passport_clarification' for r in rows),
            'quantitative_estimates':sum(r['estimated_annual_savings_rub'] is not None for r in rows),
            'seconds':seconds}


def run():
    baseline=old_engine(); result={'baseline_commit':BASELINE_COMMIT,'cases':{}}
    for name in ('legacy','physical','research','damaged_physical'):
        if name=='legacy': dataset=generate_dataset(42,office_count=30,months=12)
        elif name=='research': dataset,_=generate_research_dataset(202,office_count=500,months=36,end_period='2026-11',anomaly_seed=1202,anomaly_office_fraction=.2)
        else:
            dataset=generate_dataset(42,office_count=100,months=24,end_period='2026-11',consumption_model='physical')
            if name=='damaged_physical': dataset,_=corrupt_dataset(dataset,corruption_seed=42)
        quality=validate_dataset(dataset,config={'deduplicate_identical':True})
        features=build_features(dataset,quality_report=quality)
        context=prepare_economic_data(dataset,quality_report=quality,feature_result=features)
        predictions=detect_statistical_anomalies(features)
        args={'feature_result':features,'statistical_predictions':predictions,'economic_context':context}
        start=time.perf_counter(); old=baseline(dataset,**args); old_time=time.perf_counter()-start
        start=time.perf_counter(); new=generate_recommendations(dataset,**args); new_time=time.perf_counter()-start
        matrix=generate_recommendations(dataset,config={'include_applicability_matrix':True},**args)
        excluded=Counter(r['applicability_status'] for r in matrix if r['catalog_id'] and r['applicability_status'] in ('insufficient_data','not_applicable'))
        result['cases'][name]={'before':summarize(old,dataset['post_offices'],old_time),
            'after':summarize(new,dataset['post_offices'],new_time),
            'excluded_by_status':dict(sorted(excluded.items()))}
        print(name, len(old), len(new), flush=True)
    return result


if __name__=='__main__':
    Path('ml/RECOMMENDATION_DIAGNOSTICS.json').write_text(json.dumps(run(),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
