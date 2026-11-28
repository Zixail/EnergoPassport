"""Read-only response profiles. Filtering is not an authorization check."""
from collections import Counter
from copy import deepcopy
import json


def build_result_view(result, *, profile='summary', office_id=None):
    if not isinstance(result, dict):
        raise TypeError('result must be a dictionary')
    if profile == 'full':
        return deepcopy(result)
    if profile not in ('summary', 'office'):
        raise ValueError('unknown result profile')
    status = result.get('module_status') or {}
    common = {'schema_version': result.get('schema_version'),
              'pipeline_status': result.get('status'), 'module_status': status,
              'warnings': result.get('warnings'), 'limitations': result.get('limitations')}
    quality = result.get('data_quality')
    predictions = result.get('statistical_predictions') or []
    forests = result.get('isolation_forest_predictions') or []
    recommendations = result.get('recommendations') or []
    economics = result.get('economic_summary')
    baselines = economics.get('baselines', []) if isinstance(economics, dict) else []
    if profile == 'summary':
        def predictions_summary(rows, module):
            if status.get(module, {}).get('status') not in ('ok', 'partial'):
                return None
            counts = Counter((r.get('resource_code'), r.get('status')) for r in rows)
            return [{'resource_code': r, 'status': s, 'count': n} for (r, s), n in sorted(counts.items(), key=lambda item: (str(item[0][0]), str(item[0][1])))]
        rec_counts = Counter((r.get('recommendation_type'), r.get('applicability_status'))
                             for r in recommendations)
        available = status.get('recommendations', {}).get('status') in ('ok', 'partial')
        summary = quality.get('summary') if isinstance(quality, dict) else None
        features = result.get('feature_summary')
        view = dict(common, profile='summary',
                    office_count=summary.get('checked_entities', {}).get('post_offices') if summary else None,
                    observation_count=features.get('observations') if isinstance(features, dict) else None,
                    data_quality_summary=summary,
                    statistical_by_resource_status=predictions_summary(predictions, 'statistical_detector'),
                    isolation_forest_by_resource_status=predictions_summary(forests, 'isolation_forest'),
                    recommendations_by_type_applicability=(
                        [{'recommendation_type': t, 'applicability_status': a, 'count': n}
                         for (t, a), n in sorted(rec_counts.items(), key=lambda item: (str(item[0][0]), str(item[0][1])))] if available else None),
                    economic_estimate_count=(sum(r.get('estimated_annual_savings_rub') is not None
                                                  for r in recommendations) if available else None))
    else:
        if office_id is None or isinstance(office_id, bool) or not isinstance(office_id, (int, str)):
            raise ValueError('office_id must be an integer or string')
        def own(rows):
            return [r for r in rows if r.get('office_id') == office_id and type(r.get('office_id')) is type(office_id)]
        issues = quality.get('issues', []) if isinstance(quality, dict) else []
        related = [i for i in issues if (i.get('office_id') == office_id and type(i.get('office_id')) is type(office_id))
                   or (i.get('entity_type') == 'post_offices' and i.get('entity_id') == office_id
                       and type(i.get('entity_id')) is type(office_id))]
        stat_rows, if_rows, rec_rows, base_rows = map(own, (predictions, forests, recommendations, baselines))
        # The pipeline does not include an office registry, so lack of rows is not proof of absence.
        found = bool(related or stat_rows or if_rows or rec_rows or base_rows)
        view = dict(common, profile='office', office_id=office_id,
                    office_status='available' if found else 'unknown_or_unavailable',
                    data_quality_issues=related if quality is not None else None,
                    statistical_predictions=stat_rows if status.get('statistical_detector', {}).get('status') in ('ok', 'partial') else None,
                    isolation_forest_predictions=if_rows if status.get('isolation_forest', {}).get('status') in ('ok', 'partial') else None,
                    recommendations=rec_rows if status.get('recommendations', {}).get('status') in ('ok', 'partial') else None,
                    economic_baselines=base_rows if economics is not None else None)
    output = deepcopy(view)
    json.dumps(output, allow_nan=False)
    return output
