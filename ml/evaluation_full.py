"""Fixed-seed calibration and held-out evaluation for PATCH 05B."""
from collections import Counter, defaultdict
import gc
import hashlib
import json
import pickle
import statistics
import time

from data.anomaly_injection import generate_research_dataset, TYPES, SEVERITIES
from ml.feature_engineering import build_features
from ml.statistical_detector import detect_statistical_anomalies, DEFAULT_CONFIG as STATISTICAL_CONFIG
from ml.isolation_forest_detector import fit_isolation_forest, predict_isolation_forest
from ml.evaluation import (baseline_predictions, join_predictions, metrics, calibrate_thresholds,
                           apply_threshold, event_metrics, rank_at_k, key)

CONFIG={'train':(1000,101,1101,.40),'validation':(500,202,1202,.20),
        'test_a':(500,501,1501,.15),'test_b':(500,502,1502,.15),'test_c':(500,503,1503,.15),
        'rare_events':(500,601,1601,.05),'clean_control':(500,701,1701,.0)}


def summarize_tests(report):
    output={}
    for mode in ('conservative','balanced','sensitive'):
        output[mode]={}
        for model in ('statistical','if_raw','if_directional','always_normal','random','confirmation'):
            output[mode][model]={}
            for metric in ('precision','recall','f1','f0_5','fpr','average_precision','economic_recall','coverage'):
                values=[report['sets'][name]['modes'][mode][model]['all'][metric] for name in ('test_a','test_b','test_c')]
                valid=[v for v in values if v is not None]
                output[mode][model][metric]={'values':values,'mean':statistics.mean(valid) if valid else None,
                    'std_sample':statistics.stdev(valid) if len(valid)>1 else None}
    return output


def _signature(office):
    s={k:v for k,v in office.items() if k not in ('id','name','address','postal_code')}
    return hashlib.sha256(json.dumps(s,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()


def _scores(features, bundle, dataset):
    return {'statistical':detect_statistical_anomalies(features),
            'if_raw':predict_isolation_forest(bundle,features),
            'if_directional':predict_isolation_forest(bundle,features,config={'mode':'directional'}),
            'random':baseline_predictions(dataset['meter_readings'],'random_ranking'),
            'always_normal':baseline_predictions(dataset['meter_readings'],'always_normal')}


def _apply(predictions, calibration, mode, resource_calibrations=None):
    result={}
    for model,rows in predictions.items():
        if model=='always_normal': result[model]=rows; continue
        global_setting=calibration[model][mode]
        global_threshold=global_setting['threshold'] if global_setting is not None else None
        if resource_calibrations is None:
            result[model]=apply_threshold(rows,global_threshold,directional=model=='if_directional')
        else:
            grouped=defaultdict(list)
            for row in rows: grouped[row['resource_code']].append(row)
            result[model]=[]
            for resource,subset in grouped.items():
                local=resource_calibrations[model].get(resource,{})
                threshold=local[mode]['threshold'] if mode in local and local[mode] is not None else global_threshold
                result[model].extend(apply_threshold(subset,threshold,directional=model=='if_directional'))
    stat={key(p):p for p in result['statistical']}; forest={key(p):p for p in result['if_directional']}
    combined=[]
    for k,p in stat.items():
        other=forest.get(k); available=bool(p['prediction_available'] and other and other['prediction_available'])
        combined.append(dict(office_id=k[0],resource_code=k[1],period=k[2],model_name='confirmation',
            anomaly_score=None,predicted_anomaly=bool(available and p['predicted_anomaly'] and other['predicted_anomaly']),
            prediction_available=available,status='normal' if available else 'insufficient_data'))
    result['confirmation']=combined
    return result


def _metrics(pairs, events, model):
    m=metrics(pairs); m['alerts_per_1000']=(m['tp']+m['fp'])*1000/len(pairs) if pairs else None
    m['detected_cost_per_tp']=m['detected_positive_excess_cost']/m['tp'] if m['tp'] else None
    m['fp_per_1000_rub']=m['fp']*1000/m['detected_positive_excess_cost'] if m['detected_positive_excess_cost'] else None
    if model=='if_directional':
        m['average_precision']=None; m['roc_auc']=None
    e=event_metrics(pairs,events); details=e.pop('details'); m['events']=e
    m['scenarios']={}; m['intensity']={}
    for field,groupname in (('type','scenarios'),('severity','intensity')):
        for value in (TYPES if field=='type' else SEVERITIES):
            ids={i for i,x in details.items() if x[field]==value}
            subset=[(t,p) for t,p in pairs if t.get('event_id') in ids and t['is_anomaly']]
            hits=sum(bool(p and p.get('prediction_available') and p.get('predicted_anomaly')) for _,p in subset)
            detected=sum(details[i]['detected'] for i in ids)
            m[groupname][value]={'positive_observations':len(subset),'recall':hits/len(subset) if subset else None,
                'events':len(ids),'event_recall':detected/len(ids) if ids else None}
    return m


def _evaluate(truth, selected, events):
    indices={model:{key(p):p for p in rows} for model,rows in selected.items()}
    common={key(t) for t in truth if all(indices[m].get(key(t),{}).get('prediction_available',False)
        for m in ('statistical','if_raw','if_directional'))}
    results={}
    for model,rows in selected.items():
        pairs=join_predictions(truth,rows); all_metrics=_metrics(pairs,events,model)
        available=[pair for pair in pairs if pair[1] and pair[1].get('prediction_available')]
        scored=metrics(available); comparable=metrics([pair for pair in pairs if key(pair[0]) in common])
        if model=='if_directional':
            scored['average_precision']=scored['roc_auc']=None
            comparable['average_precision']=comparable['roc_auc']=None
        by_resource={r:metrics([pair for pair in pairs if pair[0]['resource_code']==r]) for r in sorted({t['resource_code'] for t in truth})}
        if model=='if_directional':
            for m in by_resource.values(): m['average_precision']=m['roc_auc']=None
        results[model]={'all':all_metrics,'available':scored,'common_subset':comparable,'by_resource':by_resource}
    return results


def _ranking_diagnostics(pairs):
    ordered=[(p['anomaly_score'],bool(t['is_anomaly']),key(t)) for t,p in pairs
             if p and p.get('prediction_available') and p.get('anomaly_score') is not None]
    ordered.sort(key=lambda x:(-x[0],str(x[2])))
    positives=sum(y for _,y,_ in ordered); seen=tp=0; points=[]
    while seen<len(ordered):
        end=seen
        while end<len(ordered) and ordered[end][0]==ordered[seen][0]:
            tp+=ordered[end][1]; end+=1
        if not points or end>=len(ordered) or end//max(1,len(ordered)//500)>seen//max(1,len(ordered)//500):
            points.append({'threshold':ordered[seen][0],'precision':tp/end,'recall':tp/positives if positives else None})
        seen=end
    distributions={}
    for flag,label in ((True,'positive'),(False,'negative')):
        vals=sorted(score for score,y,_ in ordered if y==flag)
        distributions[label]={'count':len(vals),'min':vals[0] if vals else None,
            'median':statistics.median(vals) if vals else None,'p95':vals[int((len(vals)-1)*.95)] if vals else None,
            'max':vals[-1] if vals else None}
    result=metrics(pairs); prevalence=sum(t['is_anomaly'] for t,_ in pairs)/len(pairs) if pairs else None
    scored_prevalence=positives/len(ordered) if ordered else None
    return {'metrics':result,'top_k':rank_at_k(pairs),'score_distribution':distributions,'pr_curve_sampled':points,
            'positive_fraction':prevalence,'scored_positive_fraction':scored_prevalence,
            'ap_over_random_prevalence':result['average_precision']/scored_prevalence if result['average_precision'] is not None and scored_prevalence else None}


def _expected_errors(truth,predictions):
    by_resource=defaultdict(list)
    for t,p in join_predictions(truth,predictions):
        if p and p.get('expected_consumption') is not None:
            by_resource[t['resource_code']].append((t,p))
    out={}
    for resource,rows in by_resource.items():
        n=len(rows); den=sum(abs(t['baseline_consumption']) for t,p in rows)
        abs_err=sum(abs(p['expected_consumption']-t['baseline_consumption']) for t,p in rows)
        excess_err=sum(abs(p['estimated_excess_consumption']-max(0,t['excess_consumption'])) for t,p in rows)
        out[resource]={'count':n,'expected_mae':abs_err/n,'expected_wape':abs_err/den if den else None,
                       'positive_excess_mae':excess_err/n}
    return out


def run_full(profile='full'):
    start_all=time.perf_counter(); cfg=CONFIG if profile=='full' else {k:(30,a,b,c) for k,(_,a,b,c) in CONFIG.items()}
    report={'profile':profile,'configuration':cfg,'end_period':'2026-11','statistical_config':dict(STATISTICAL_CONFIG),
        'random_seed':2026,'direction_rule':'positive historical OR positive peer deviation; unknown direction is unavailable only for raw alerts',
        'threshold_rules':{'conservative':'max economic recall at FPR <= 0.001',
        'balanced':'max F0.5 at FPR <= 0.005, then economic recall, then lower FPR','sensitive':'max recall at FPR <= 0.01, then economic recall'},
        'resource_min_positive':20,'resource_min_negative':100,'sets':{},'limitations':['No controlled Scenario Challenge in this run.',
        'Different synthetic seeds do not establish infrastructure independence; passport templates and office IDs repeat.',
        'Test A physical/anomaly seeds were used by the earlier PATCH 04C quick training sample; no earlier fitted model was reused.',
        'A first full run was inspected before correcting the zero-alert F0.5 tie in calibration; therefore these Test sets are not strictly blind. The correction was based on the validation calibration edge case, not test outcomes.',
        'Directional IF has no standalone AP/ROC-AUC; Raw IF ranking remains separate.',
        'No calibrated probability, confidence intervals, or external validation.']}
    calibrations=None; resource_calibrations=None; train_signatures=None; train_ids=None; bundle=None
    for name,(n,seed,aseed,fraction) in cfg.items():
        print('dataset '+name,flush=True); started=time.perf_counter()
        dataset,truth=generate_research_dataset(seed,office_count=n,months=36,end_period='2026-11',anomaly_seed=aseed,anomaly_office_fraction=fraction)
        gen=time.perf_counter()-started
        signatures={_signature(o) for o in dataset['post_offices']}; ids={o['id'] for o in dataset['post_offices']}
        entry={'offices':n,'observations':len(truth['observations']),'positive_observations':sum(t['is_anomaly'] for t in truth['observations']),
            'events':len(truth['events']),'generation_seconds':gen,'passport_signatures':len(signatures)}
        if train_signatures is None: train_signatures=signatures; train_ids=ids
        else:
            entry['shared_passport_signatures_with_train']=len(signatures & train_signatures)
            entry['shared_office_ids_with_train']=len(ids & train_ids)
        started=time.perf_counter(); features=build_features(dataset); entry['feature_seconds']=time.perf_counter()-started
        if name=='train':
            started=time.perf_counter(); bundle=fit_isolation_forest(features); entry['training_seconds']=time.perf_counter()-started
            entry['training']=bundle['training']; entry['model_size_bytes']=len(pickle.dumps(bundle,protocol=pickle.HIGHEST_PROTOCOL))
            entry['features']={r:m['features'] for r,m in bundle['models'].items()}; entry['model_config']=bundle['config']
        else:
            started=time.perf_counter(); predictions=_scores(features,bundle,dataset); entry['inference_seconds']=time.perf_counter()-started
            if name=='validation':
                started=time.perf_counter(); calibrations={}; resource_calibrations={}; ranking={}; channels={}
                for model in ('statistical','if_raw','if_directional','random'):
                    pairs=join_predictions(truth['observations'],predictions[model])
                    calibrations[model]=calibrate_thresholds(pairs,split='validation',directional=model=='if_directional')
                    resource_calibrations[model]={}
                    for r in sorted({t['resource_code'] for t in truth['observations']}):
                        sub=[x for x in pairs if x[0]['resource_code']==r]; pos=sum(t['is_anomaly'] for t,_ in sub)
                        resource_calibrations[model][r]=(calibrate_thresholds(sub,split='validation',directional=model=='if_directional')
                            if pos>=20 and len(sub)-pos>=100 else {'uncalibrated':'fallback global','positives':pos,'negatives':len(sub)-pos})
                    if model!='if_directional':
                        ranking[model]=_ranking_diagnostics(pairs)
                for t,p in join_predictions(truth['observations'],predictions['statistical']):
                    for channel,ev in p.get('evidence',{}).items() if p else []:
                        x=channels.setdefault(channel,{'available':0,'alerts':0,'tp':0,'fp':0,'detected_positive_excess_cost':0})
                        x['available']+=1
                        if ev.get('score') is not None and ev['score']>=.7:
                            x['alerts']+=1; x['tp']+=bool(t['is_anomaly']); x['fp']+=not t['is_anomaly']
                            if t['is_anomaly']: x['detected_positive_excess_cost']+=max(0,t['excess_cost_rub'])
                report['calibration']={'global':calibrations,'resource_diagnostics':resource_calibrations,'ranking':ranking,'channels_at_0_7':channels,
                    'note':'Global thresholds fixed here and applied to all subsequent sets; resource diagnostics require at least 20 positive and 100 negative labels.'}
                entry['calibration_seconds']=time.perf_counter()-started
                print('Calibration frozen',flush=True)
            if calibrations is None: raise RuntimeError('calibration must precede test')
            started=time.perf_counter(); entry['modes']={}
            for mode in ('conservative','balanced','sensitive'):
                selected=_apply(predictions,calibrations,mode)
                entry['modes'][mode]=_evaluate(truth['observations'],selected,truth['events'])
                del selected
            selected=_apply(predictions,calibrations,'balanced',resource_calibrations)
            entry['resource_balanced']=_evaluate(truth['observations'],selected,truth['events'])
            del selected
            entry['statistical_expected_errors_by_resource']=_expected_errors(truth['observations'],predictions['statistical'])
            entry['metrics_seconds']=time.perf_counter()-started
            del predictions
        report['sets'][name]=entry
        del dataset,truth,features
        gc.collect()
    report['test_summary']=summarize_tests(report)
    from ml.evaluation_quality import run_quality
    report['quality_experiment']=run_quality(bundle,calibrations)
    from ml.evaluation_grouped import run_grouped
    report['grouped_experiment']=run_grouped()
    report['total_seconds']=time.perf_counter()-start_all
    return report
