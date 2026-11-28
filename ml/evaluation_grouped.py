"""Additional office-held-out evaluation with within-split peer features."""
import random
import time

from data.anomaly_injection import generate_research_dataset
from ml.feature_engineering import build_features
from ml.isolation_forest_detector import fit_isolation_forest
from ml.evaluation import calibrate_thresholds, join_predictions
from ml.evaluation_full import _scores, _apply, _evaluate, _signature


def split_offices(ids, seed=8101):
    ids=sorted(ids); random.Random(seed).shuffle(ids)
    a=int(len(ids)*.6); b=int(len(ids)*.8)
    return {'train':set(ids[:a]),'validation':set(ids[a:b]),'test':set(ids[b:])}


def _subset(dataset, ids):
    out=dict(dataset)
    out['post_offices']=[o for o in dataset['post_offices'] if o['id'] in ids]
    for section in ('office_equipment','meters','meter_readings','maintenance_tasks'):
        out[section]=[r for r in dataset[section] if r.get('office_id') in ids]
    return out


def temporal_split(periods):
    periods=sorted(periods)
    if len(periods)!=36 or len(set(periods))!=36: raise ValueError('36 distinct months required')
    return {'train':set(periods[:24]),'validation':set(periods[24:30]),'test':set(periods[30:])}


def _temporal(dataset,truth):
    periods=temporal_split(dataset['periods']); features=build_features(dataset)
    bundle=fit_isolation_forest({'rows':[r for r in features['rows'] if r['period'] in periods['train']]})
    predictions=_scores(features,bundle,dataset)
    validation=[t for t in truth['observations'] if t['period'] in periods['validation']]
    val_predictions={m:[p for p in rows if p['period'] in periods['validation']] for m,rows in predictions.items()}
    calibration={m:calibrate_thresholds(join_predictions(validation,val_predictions[m]),split='validation',directional=m=='if_directional')
                 for m in ('statistical','if_raw','if_directional','random')}
    test=[t for t in truth['observations'] if t['period'] in periods['test']]
    test_predictions={m:[p for p in rows if p['period'] in periods['test']] for m,rows in predictions.items()}
    test_start=min(periods['test']); val_start=min(periods['validation'])
    events=[e for e in truth['events'] if e['end_period']>=test_start]
    onset=[e for e in events if e['start_period']>=test_start]
    onset_ids={e['event_id'] for e in onset}
    selected=_apply(test_predictions,calibration,'balanced')
    results=_evaluate(test,selected,events)
    onset_labels=[t for t in test if t.get('event_id') in onset_ids]
    onset_by_model={}
    for model,rows in selected.items():
        from ml.evaluation import event_metrics, key
        idx={key(p):p for p in rows}
        pairs=[(t,idx.get(key(t))) for t in onset_labels]
        e=event_metrics(pairs,onset); e.pop('details'); onset_by_model[model]=e
    return {'periods':{k:sorted(v) for k,v in periods.items()},'calibration':calibration,
        'boundary_crossing_train_validation':sum(e['start_period']<val_start<=e['end_period'] for e in truth['events']),
        'boundary_crossing_validation_test':sum(e['start_period']<test_start<=e['end_period'] for e in truth['events']),
        'test_events_starting_in_test':len(onset),'balanced':results,'onset_event_metrics':onset_by_model,
        'note':'Historical features use earlier months only; same-period peer groups include all offices. Test contains ongoing and new events.'}


def run_grouped():
    start=time.perf_counter()
    dataset,truth=generate_research_dataset(801,office_count=300,months=36,end_period='2026-11',
        anomaly_seed=1801,anomaly_office_fraction=.4)
    groups=split_offices([o['id'] for o in dataset['post_offices']]); bundle=None; calibration=None; output={}
    signature_sets={}
    for name in ('train','validation','test'):
        offices=groups[name]; subset=_subset(dataset,offices)
        signature_sets[name]={_signature(o) for o in subset['post_offices']}
        labels=[x for x in truth['observations'] if x['office_id'] in offices]
        events=[x for x in truth['events'] if x['office_id'] in offices]
        features=build_features(subset)
        item={'offices':len(offices),'observations':len(labels),'positive_observations':sum(x['is_anomaly'] for x in labels),'events':len(events)}
        if name=='train': bundle=fit_isolation_forest(features)
        else:
            predictions=_scores(features,bundle,subset)
            if name=='validation':
                calibration={m:calibrate_thresholds(join_predictions(labels,predictions[m]),split='validation',directional=m=='if_directional')
                             for m in ('statistical','if_raw','if_directional','random')}
                item['calibration']=calibration
            else:
                selected=_apply(predictions,calibration,'balanced')
                item['balanced']=_evaluate(labels,selected,events)
        output[name]=item
    output['office_overlap']={a+'_'+b:len(groups[a]&groups[b]) for a,b in (('train','validation'),('train','test'),('validation','test'))}
    output['passport_signature_overlap']={a+'_'+b:len(signature_sets[a]&signature_sets[b]) for a,b in (('train','validation'),('train','test'),('validation','test'))}
    output['config']={'office_count':300,'months':36,'physical_seed':801,'anomaly_seed':1801,'office_split_seed':8101,
        'note':'Peer features computed independently within each split; events remain entirely within one office split.'}
    print('Temporal 24/6/6',flush=True)
    output['temporal_experiment']=_temporal(dataset,truth)
    output['seconds']=time.perf_counter()-start
    return output
