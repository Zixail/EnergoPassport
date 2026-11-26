"""Prespecified independent-seed development study; not a final test."""
import argparse
from collections import Counter
import gc
import hashlib
import json
from pathlib import Path
import tempfile
import time

from data.anomaly_injection import generate_research_dataset
from ml.feature_engineering import build_features
from ml.isolation_forest_detector import fit_isolation_forest, predict_isolation_forest, save_model_bundle, load_model_bundle
from ml.evaluation import join_predictions, metrics

SETS = {'train':(1000,101,1101,.40), 'validation':(500,202,1202,.20),
        'development':(500,303,1303,.15), 'clean_control':(500,404,1404,0.0)}


def _passport(office):
    # Identity-independent exact matches; captures fixed templates conservatively.
    payload = {k:v for k,v in office.items() if k not in ('id', 'name', 'postal_code', 'address')}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()


def run():
    report={'sets':{}, 'independence_note':'Distinct random seeds; repeated passport templates and identifiers do not establish independent real offices.'}
    baseline_signatures = None; baseline_ids = None; bundle = None
    for name,(count,physical_seed,anomaly_seed,fraction) in SETS.items():
        print('Generating '+name,flush=True)
        start=time.perf_counter()
        dataset, truth = generate_research_dataset(physical_seed,office_count=count,months=36,end_period='2026-11',
            anomaly_seed=anomaly_seed,anomaly_office_fraction=fraction)
        generation=time.perf_counter()-start
        signatures={_passport(o) for o in dataset['post_offices']}; ids={o['id'] for o in dataset['post_offices']}
        result={'offices':count,'physical_seed':physical_seed,'anomaly_seed':anomaly_seed,
                'affected_office_fraction_requested':fraction, 'positive_observations':sum(t['is_anomaly'] for t in truth['observations']),
                'observations':len(truth['observations']), 'generation_seconds':generation,
                'distinct_passport_signatures':len(signatures)}
        if baseline_signatures is not None:
            result['shared_passport_signatures_with_train']=len(signatures & baseline_signatures)
            result['shared_office_ids_with_train']=len(ids & baseline_ids)
        else: baseline_signatures=signatures; baseline_ids=ids
        print('Features '+name,flush=True)
        start=time.perf_counter(); features=build_features(dataset); result['feature_seconds']=time.perf_counter()-start
        del dataset
        if name=='train':
            del truth
            print('Training',flush=True)
            start=time.perf_counter(); bundle=fit_isolation_forest(features); result['fit_seconds']=time.perf_counter()-start
            result['training']=bundle['training']
            result['features']={r:m['features'] for r,m in bundle['models'].items()}
            result['thresholds']={r:m['threshold'] for r,m in bundle['models'].items()}
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/'model.pkl'; save_model_bundle(bundle,path); result['model_size_bytes']=path.stat().st_size
                start=time.perf_counter(); restored=load_model_bundle(path); result['load_seconds']=time.perf_counter()-start
                sample={'rows':features['rows'][:100], 'excluded':[]}
                result['reload_predictions_identical']=predict_isolation_forest(bundle,sample)==predict_isolation_forest(restored,sample)
                del restored, sample
        else:
            result['models']={}
            for mode in ('raw','directional'):
                print('Inference '+name+' '+mode,flush=True)
                start=time.perf_counter(); predictions=predict_isolation_forest(bundle,features,config={'mode':mode}); elapsed=time.perf_counter()-start
                pairs=join_predictions(truth['observations'],predictions)
                result['models'][mode]={'metrics':metrics(pairs),'statuses':dict(Counter(p['status'] for p in predictions)),
                    'inference_seconds':elapsed,'observations_per_second':len(predictions)/elapsed,
                    'by_resource':{r:metrics([pair for pair in pairs if pair[0]['resource_code']==r])
                                   for r in sorted({pair[0]['resource_code'] for pair in pairs})}}
                del predictions,pairs
        report['sets'][name]=result
        del features
        if name!='train': del truth
        gc.collect()
    report['sklearn_version']=bundle['sklearn_version']; report['config']=bundle['config']
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--output',type=Path)
    parser.add_argument('--overwrite',action='store_true'); args=parser.parse_args()
    if args.output and args.output.exists() and not args.overwrite: parser.error('output exists; use --overwrite')
    report=run()
    if args.output:
        with args.output.open('w' if args.overwrite else 'x',encoding='utf-8') as f: json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    else: print(json.dumps(report,ensure_ascii=False,allow_nan=False))


if __name__=='__main__': main()
