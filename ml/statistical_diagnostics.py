"""Run the fixed statistical-detector diagnostics without persisting datasets."""
import argparse
from collections import Counter
import gc
import json
from pathlib import Path
import time

from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml.feature_engineering import build_features
from ml.statistical_detector import detect_statistical_anomalies, DEFAULT_CONFIG
from ml.evaluation import join_predictions, metrics


def run():
    reports = {}
    configurations = [('legacy_30x12', 30, 12), ('physical_100x24', 100, 24),
                      ('research_500x36', 500, 36), ('damaged_physical_100x24', 100, 24)]
    for name, offices, months in configurations:
        print(name, flush=True)
        start = time.perf_counter(); truth = None
        if name.startswith('research'):
            dataset, truth = generate_research_dataset(42, office_count=offices, months=months,
                end_period='2026-11', anomaly_seed=2026, anomaly_office_fraction=.15)
        else:
            dataset = generate_dataset(42, office_count=offices, months=months, end_period='2026-11',
                consumption_model='legacy' if name.startswith('legacy') else 'physical')
            if name.startswith('damaged'):
                dataset, _ = corrupt_dataset(dataset, corruption_seed=42)
        generated = time.perf_counter() - start
        start = time.perf_counter(); features = build_features(dataset); feature_time = time.perf_counter()-start
        start = time.perf_counter(); predictions = detect_statistical_anomalies(features); inference = time.perf_counter()-start
        resources = sorted({p['resource_code'] for p in predictions})
        summary = {'observations':len(predictions), 'statuses':dict(Counter(p['status'] for p in predictions)),
            'channels':dict(Counter(c for p in predictions for c in p['evidence'])),
            'by_resource':{}, 'timings_seconds':{'generation':generated, 'features_including_quality':feature_time,
                'quality':features['timings_seconds']['quality'], 'detector':inference},
            'inference_observations_per_second':len(predictions)/inference if inference else None,
            'quality_summary':features['summary']['quality_summary']}
        for resource in resources:
            rows = [p for p in predictions if p['resource_code'] == resource]
            summary['by_resource'][resource] = {'observations':len(rows),
                'statuses':dict(Counter(p['status'] for p in rows)),
                'channels':dict(Counter(c for p in rows for c in p['evidence']))}
        if truth is not None:
            pairs = join_predictions(truth['observations'], predictions)
            summary['metrics'] = metrics(pairs)
            for resource in resources:
                summary['by_resource'][resource]['metrics'] = metrics([pair for pair in pairs if pair[0]['resource_code'] == resource])
        else:
            summary['metrics'] = None
        reports[name] = summary
        del dataset, truth, features, predictions
        if 'pairs' in locals(): del pairs
        gc.collect()
    return {'configuration':DEFAULT_CONFIG, 'research_seed':42, 'research_anomaly_seed':2026,
            'research_affected_office_fraction':.15, 'end_period':'2026-11', 'datasets':reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    if args.output and args.output.exists() and not args.overwrite:
        parser.error('output exists; use --overwrite')
    report = run()
    if args.output:
        with args.output.open('w' if args.overwrite else 'x', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    else:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__': main()
