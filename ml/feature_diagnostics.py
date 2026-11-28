"""Reproducible feature coverage and label-independent statistical audit."""
import argparse
from collections import Counter, defaultdict
import gc
import json
import math
from pathlib import Path
import statistics
import sys

from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.feature_engineering import build_features


def stats(rows, schema):
    by_resource=defaultdict(list)
    for row in rows: by_resource[row['resource_code']].append(row)
    result={}; constant=[]; near_constant=[]; empty=[]; correlations=[]; duplicates=[]; range_notes=[]
    for resource, group in sorted(by_resource.items()):
        metrics={}
        for spec in schema:
            if resource not in spec['resources']: continue
            name=spec['name']
            vals=[r['features'][name] for r in group if r['features'][name] is not None]
            if not vals:
                metrics[name]={'valid':0,'missing':len(group)}; empty.append([resource,name]); continue
            ordered=sorted(vals); counts=Counter(vals)
            metrics[name]={'valid':len(vals),'missing':len(group)-len(vals),'min':ordered[0],'max':ordered[-1],
                           'median':statistics.median(ordered),'p5':ordered[int((len(vals)-1)*.05)],
                           'p95':ordered[int((len(vals)-1)*.95)],'unique':len(counts)}
            if spec['type']=='number' and metrics[name]['median'] and abs(metrics[name]['p95']/metrics[name]['median'])>100:
                range_notes.append([resource,name,'p95/median exceeds 100; inspect scale and zero-heavy distribution'])
            if name=='robust_z' and max(abs(ordered[0]),abs(ordered[-1]))>50:
                range_notes.append([resource,name,'absolute robust_z exceeds 50; inspect small MAD'])
            if len(counts)==1: constant.append([resource,name])
            elif max(counts.values())/len(vals)>=.99: near_constant.append([resource,name])
        result[resource]=metrics
        # Correlation is a deterministic sample for exploratory audit; no feature selection or labels.
        stride=max(1,math.ceil(len(group)/512)); sample=group[::stride][:512]
        names=[s['name'] for s in schema if resource in s['resources'] and s['type']=='number']
        for i,a in enumerate(names):
            for b in names[i+1:]:
                pairs=[(r['features'][a],r['features'][b]) for r in sample if r['features'][a] is not None and r['features'][b] is not None]
                if len(pairs)<3: continue
                if all(x==y for x,y in pairs): duplicates.append([resource,a,b,len(pairs)])
                mx=statistics.mean(x for x,y in pairs); my=statistics.mean(y for x,y in pairs)
                xx=sum((x-mx)**2 for x,y in pairs); yy=sum((y-my)**2 for x,y in pairs)
                if xx and yy:
                    corr=sum((x-mx)*(y-my) for x,y in pairs)/math.sqrt(xx*yy)
                    if abs(corr)>=.995: correlations.append([resource,a,b,round(corr,5),len(pairs)])
    return {'by_resource':result,'constant':constant,'near_constant':near_constant,'fully_missing':empty,
            'sampled_duplicate_pairs':duplicates,'sampled_strong_correlations':correlations,'range_notes':range_notes,
            'audit_note':'Корреляции и равенство рассчитаны на равномерной детерминированной подвыборке не более 512 строк на ресурс; они не доказывают полное совпадение.'}


def run(name,dataset,truth=None):
    result=build_features(dataset)
    summary=result['summary']
    missing=Counter(reason for row in result['rows'] for reason in row['missing_reasons'].values())
    report={'dataset':name,'summary':summary,'timings_seconds':result['timings_seconds'],
            'excluded_reasons':dict(Counter(x['reason'] for x in result['excluded'])),
            'missing_reasons':dict(missing),'statistical_audit':stats(result['rows'],result['feature_schema'])}
    if truth is not None:
        positives={(l['office_id'],l['resource_code'],l['period']) for l in truth['observations'] if l['is_anomaly']}
        included={(r['office_id'],r['resource_code'],r['period']):r for r in result['rows']}
        preserved=[included[key] for key in positives if key in included and included[key]['features']['consumption'] is not None]
        report['truth_coverage']={'positive_before':len(positives),'positive_after':len(preserved),
            'excluded_positive':len(positives)-len(preserved),
            'excluded_reasons':dict(Counter('missing_observation' if key not in included else included[key]['metadata']['completeness'] for key in positives if key not in included or included[key]['features']['consumption'] is None)),
            'positive_lag12_available':sum(r['features']['lag_12'] is not None for r in preserved),
            'positive_peer_available':sum(r['features']['peer_median_per_m2'] is not None for r in preserved)}
    return report


def main():
    if hasattr(sys.stdout,'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(); p.add_argument('--include-1000',action='store_true'); p.add_argument('--output')
    args=p.parse_args(); reports=[]
    configurations=[('legacy_30x12',30,12,'legacy'),('physical_100x24',100,24,'physical'),('research_500x36',500,36,'research'),('damaged_physical_100x24',100,24,'damaged')]
    if args.include_1000: configurations.append(('physical_1000x36',1000,36,'physical'))
    for name,n,months,mode in configurations:
        truth=None
        if mode=='research': dataset,truth=generate_research_dataset(42,office_count=n,months=months,end_period='2026-11',anomaly_seed=2026,anomaly_office_fraction=.15)
        else:
            dataset=generate_dataset(42,office_count=n,months=months,consumption_model='legacy' if mode=='legacy' else 'physical')
            if mode=='damaged': dataset,_=corrupt_dataset(dataset,corruption_seed=42)
        report=run(name,dataset,truth)
        reports.append(report)
        print(json.dumps({'dataset':name,'summary':report['summary'],'timings_seconds':report['timings_seconds'],
                          'excluded_reasons':report['excluded_reasons'],'truth_coverage':report.get('truth_coverage')},ensure_ascii=False))
        del dataset,truth,report; gc.collect()
    if args.output:
        with Path(args.output).open('w',encoding='utf-8') as f: json.dump(reports,f,ensure_ascii=False,separators=(',',':'),allow_nan=False)

if __name__=='__main__': main()
