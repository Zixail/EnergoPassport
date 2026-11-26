"""Partial evaluation audit; production model comparison is unavailable."""
import argparse
import json
import time
from pathlib import Path

from data.anomaly_injection import generate_research_dataset
from ml.evaluation import baseline_predictions, join_predictions, metrics
from ml.feature_engineering import build_features
from ml.statistical_detector import detect_statistical_anomalies
from ml.isolation_forest_detector import fit_isolation_forest, predict_isolation_forest

CONFIG = {
    'validation': (101, 1001, .20),
    'test': (102, 1002, .15),
    'rare_events': (103, 1003, .05),
    'clean_control': (104, 1004, .0),
}


def run(profile='quick'):
    if profile != 'quick':
        raise ValueError('Full research protocol is not implemented; see EVALUATION.md')
    report = {'profile':profile, 'status':'INCOMPLETE', 'datasets':{},
              'unavailable':{'catboost':'No implementation or installed package'}}
    train_dataset, train_truth = generate_research_dataset(501, office_count=30, months=36,
        end_period='2026-11', anomaly_seed=1501, anomaly_office_fraction=.4)
    del train_truth
    forest = fit_isolation_forest(build_features(train_dataset))
    del train_dataset
    threshold = None
    for name, (physical_seed, anomaly_seed, fraction) in CONFIG.items():
        start = time.perf_counter()
        dataset, truth = generate_research_dataset(physical_seed, office_count=30, months=36,
            end_period='2026-11', anomaly_seed=anomaly_seed, anomaly_office_fraction=fraction)
        generation = time.perf_counter() - start
        # Predictions are produced exclusively from observable reading keys.
        predictions = {model:baseline_predictions(dataset['meter_readings'], model)
                       for model in ('always_normal','random_ranking')}
        features = build_features(dataset)
        predictions['statistical_detector'] = detect_statistical_anomalies(features)
        predictions['isolation_forest_raw'] = predict_isolation_forest(forest, features)
        predictions['isolation_forest_directional'] = predict_isolation_forest(forest, features, config={'mode':'directional'})
        if name == 'validation':
            # Prespecified grid and F1 criterion; tie chooses the highest threshold.
            candidates = []
            for candidate in (0.5, 0.7, 0.8, 0.9, 0.95, 0.99):
                trial = [dict(p, predicted_anomaly=p['anomaly_score'] >= candidate) for p in predictions['random_ranking']]
                score = metrics(join_predictions(truth['observations'], trial))['f1']
                candidates.append((score if score is not None else -1, candidate))
            threshold = max(candidates)[1]
        for p in predictions['random_ranking']:
            p['predicted_anomaly'] = p['anomaly_score'] >= threshold
            p['status'] = 'anomaly' if p['predicted_anomaly'] else 'normal'
        models = {}
        for model, rows in predictions.items():
            pairs = join_predictions(truth['observations'], rows)
            models[model] = {'all':metrics(pairs), 'by_resource':{resource:metrics([pair for pair in pairs if pair[0]['resource_code'] == resource])
                for resource in sorted({pair[0]['resource_code'] for pair in pairs})}}
        report['datasets'][name] = {'physical_seed':physical_seed, 'anomaly_seed':anomaly_seed,
            'offices':len(dataset['post_offices']), 'months':36, 'affected_office_fraction_requested':fraction,
            'observations':len(truth['observations']), 'positive_observations':sum(x['is_anomaly'] for x in truth['observations']),
            'events':len(truth['events']), 'generation_seconds':generation, 'models':models}
        print(f"{name}: {len(truth['observations'])} observations", flush=True)
    report['random_threshold_validation_f1'] = threshold
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('quick','full'), default='quick')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    if args.output and args.output.exists() and not args.overwrite:
        parser.error('output already exists; use --overwrite')
    try:
        report = run(args.profile)
    except ValueError as exc:
        parser.error(str(exc))
    if args.output:
        with args.output.open('w' if args.overwrite else 'x', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    else:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    main()
