"""Reproducible pipeline measurements; each run is isolated in a subprocess."""
import argparse
import ctypes
import json
import pickle
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from data.generate_seed import generate_dataset
from data.anomaly_injection import generate_research_dataset
from data.quality_corruption import corrupt_dataset
from ml import integration_pipeline as pipeline
from ml.result_views import build_result_view

CASES = ('legacy', 'physical', 'research', 'damaged_physical', 'physical_1000')
OUT = Path(__file__).with_name('INTEGRATION_DIAGNOSTICS.json')


def peak_process_bytes():
    if sys.platform != 'win32':
        return None
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ('PeakWorkingSetSize', 'WorkingSetSize',
             'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
             'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]
    c = Counters()
    c.cb = ctypes.sizeof(c)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    psapi = ctypes.WinDLL('psapi', use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    return int(c.PeakWorkingSetSize) if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(c), c.cb) else None


def generate(case):
    if case == 'legacy':
        return generate_dataset(42, office_count=30, months=12)
    if case == 'research':
        return generate_research_dataset(202, office_count=500, months=36, end_period='2026-11',
                                         anomaly_seed=1202, anomaly_office_fraction=.2)[0]
    count, months = (1000, 36) if case == 'physical_1000' else (100, 24)
    data = generate_dataset(42, office_count=count, months=months, end_period='2026-11',
                            consumption_model='physical')
    return corrupt_dataset(data, corruption_seed=42)[0] if case == 'damaged_physical' else data


def measure(case):
    start = time.perf_counter()
    data = generate(case)
    generation = time.perf_counter() - start
    stage_times = {}
    names = ('validate_dataset', 'build_features', 'analyze_network',
             'detect_statistical_anomalies', 'prepare_economic_data',
             'annual_baseline', 'generate_recommendations')
    originals = {name: getattr(pipeline, name) for name in names}
    patches = []
    for name in names:
        def wrap(*args, _name=name, **kwargs):
            begin = time.perf_counter()
            try:
                return originals[_name](*args, **kwargs)
            finally:
                stage_times[_name] = stage_times.get(_name, 0.0) + time.perf_counter() - begin
        patches.append(patch.object(pipeline, name, wrap))
    from contextlib import ExitStack
    with ExitStack() as stack:
        for item in patches:
            stack.enter_context(item)
        begin = time.perf_counter()
        result = pipeline.analyze_dataset(data)
        elapsed = time.perf_counter() - begin
    begin = time.perf_counter()
    raw = json.dumps(result, ensure_ascii=False, allow_nan=False).encode('utf-8')
    serialization = time.perf_counter() - begin
    summary = build_result_view(result)
    office_id = data['post_offices'][0]['id'] if data['post_offices'] else None
    office = build_result_view(result, profile='office', office_id=office_id) if office_id is not None else None
    quality = result['data_quality']['summary'] if result['data_quality'] else {}
    return {'offices': len(data['post_offices']), 'meters': len(data['meters']),
            'readings': len(data['meter_readings']),
            'observations': (result.get('feature_summary') or {}).get('observations'),
            'generation_seconds': generation, 'pipeline_seconds': elapsed,
            'stage_seconds': stage_times, 'serialization_seconds': serialization,
            'full_json_bytes': len(raw),
            'summary_json_bytes': len(json.dumps(summary, ensure_ascii=False, allow_nan=False).encode('utf-8')),
            'office_json_bytes': len(json.dumps(office, ensure_ascii=False, allow_nan=False).encode('utf-8')),
            'data_quality_errors': quality.get('issues_by_severity', {}).get('ERROR'),
            'quarantined_readings': quality.get('quarantined_readings'),
            'statistical_predictions': len(result['statistical_predictions']),
            'isolation_forest_predictions': len(result['isolation_forest_predictions']),
            'recommendations': len(result['recommendations']),
            'quantitative_economic_estimates': sum(r.get('estimated_annual_savings_rub') is not None
                                                   for r in result['recommendations']),
            'status': result['status'], 'module_status': result['module_status'],
            'peak_process_working_set_bytes': peak_process_bytes()}


def measure_if():
    import sklearn
    from ml.data_quality import validate_dataset
    from ml.feature_engineering import build_features
    from ml.isolation_forest_detector import fit_isolation_forest
    start = time.perf_counter()
    train = generate_dataset(777, office_count=30, months=24, end_period='2024-11', consumption_model='physical')
    q = validate_dataset(train, config={'deduplicate_identical': True})
    features = build_features(train, quality_report=q)
    prep = time.perf_counter() - start
    start = time.perf_counter()
    bundle = fit_isolation_forest(features)
    training = time.perf_counter() - start
    artifact_bytes = len(pickle.dumps(bundle, protocol=pickle.HIGHEST_PROTOCOL))
    del train, features, q
    test = generate('physical')
    times, statuses, predictions = {}, {}, {}
    for mode, model in (('without_bundle', None), ('raw', bundle), ('directional', bundle)):
        start = time.perf_counter()
        result = pipeline.analyze_dataset(test, isolation_forest_bundle=model,
                  config={'isolation_forest': {'mode': 'directional' if mode == 'directional' else 'raw'}})
        times[mode] = time.perf_counter() - start
        statuses[mode] = result['module_status']['isolation_forest']
        predictions[mode] = len(result['isolation_forest_predictions'])
    return {'training_data': 'physical seed=777, 30 offices, 24 months, end=2024-11',
            'test_data': 'physical seed=42, 100 offices, 24 months, end=2026-11',
            'independence': 'separate synthetic seeds and non-overlapping periods; office IDs may overlap',
            'training_preparation_seconds': prep, 'fit_seconds': training,
            'training_config': bundle['config'], 'model_resources': sorted(bundle['models']),
            'model_pickle_bytes': artifact_bytes, 'pipeline_seconds': times, 'if_status': statuses,
            'if_predictions': predictions, 'python': platform.python_version(), 'sklearn': sklearn.__version__,
            'peak_process_working_set_bytes': peak_process_bytes()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--single', choices=CASES + ('if',))
    args = parser.parse_args()
    if args.single:
        try:
            print(json.dumps(measure_if() if args.single == 'if' else measure(args.single),
                             ensure_ascii=False, allow_nan=False))
        except Exception as exc:
            print(json.dumps({'error': type(exc).__name__, 'detail': str(exc)[:300]}, ensure_ascii=False))
            raise SystemExit(1)
        return
    import numpy, sklearn
    report = {'python': platform.python_version(), 'numpy': numpy.__version__, 'sklearn': sklearn.__version__,
              'platform': platform.platform(), 'memory_definition': 'process lifetime peak working set in each subprocess; includes Python and native allocations; not tracemalloc',
              'cases': {}, 'if_comparison': None}
    def save():
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    for case in CASES + ('if',):
        runs = []
        for _ in range(1 if case == 'if' else 3):
            try:
                p = subprocess.run([sys.executable, '-B', '-m', 'ml.integration_diagnostics', '--single', case],
                                   capture_output=True, text=True, encoding='utf-8', timeout=300)
                try:
                    value = json.loads(p.stdout)
                except (ValueError, TypeError):
                    value = {'error': 'subprocess_failed', 'returncode': p.returncode, 'stderr': p.stderr[-400:]}
                if p.returncode and 'error' not in value:
                    value = {'error': 'subprocess_failed', 'returncode': p.returncode}
            except subprocess.TimeoutExpired:
                value = {'error': 'timeout', 'seconds': 300}
            runs.append(value)
            if case == 'if':
                report['if_comparison'] = value
            else:
                valid = [r['pipeline_seconds'] for r in runs if 'pipeline_seconds' in r]
                report['cases'][case] = {'runs': runs, 'minimum_pipeline_seconds': min(valid) if valid else None,
                                         'median_pipeline_seconds': statistics.median(valid) if valid else None}
            save()
            print(case, len(runs), value.get('pipeline_seconds', value.get('error', 'completed')), flush=True)


if __name__ == '__main__':
    main()
