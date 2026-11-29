import { useMlDiagnosticsOffice } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatDecimal, formatPeriod, formatRub } from '../../lib/format';
import { RESOURCE_LABELS, RESOURCE_UNITS_SHORT, labelOf } from '../../lib/labels';
import { Badge } from '../ui/Badges';
import { ErrorState, Skeleton } from '../ui/States';

const STAT_STATUS_LABELS: Record<string, { label: string; tone: 'green' | 'amber' | 'red' | 'slate' }> = {
  normal: { label: 'Норма', tone: 'green' },
  suspicious: { label: 'Подозрительно', tone: 'amber' },
  anomaly: { label: 'Отклонение', tone: 'red' },
  insufficient_data: { label: 'Мало истории', tone: 'slate' },
};

const IF_STATUS_LABELS: Record<string, { label: string; tone: 'green' | 'amber' | 'red' | 'slate' }> = {
  normal: { label: 'Норма', tone: 'green' },
  anomaly: { label: 'Нетипичный профиль', tone: 'red' },
  direction_unknown: { label: 'Направление не определено', tone: 'amber' },
  insufficient_data: { label: 'Мало данных', tone: 'slate' },
};

const REC_TYPE_LABELS: Record<string, string> = {
  diagnostic: 'Инструментальная диагностика',
  operational: 'Операционная мера',
  investment: 'Инвестиционная мера',
};

const APPLICABILITY_LABELS: Record<string, { label: string; tone: 'green' | 'amber' | 'slate' }> = {
  applicable: { label: 'Подтверждено по паспорту', tone: 'green' },
  requires_verification: { label: 'Требует выездной проверки', tone: 'amber' },
  insufficient_data: { label: 'Уточнить паспорт', tone: 'slate' },
  not_applicable: { label: 'Не требуется', tone: 'slate' },
};

const COMPLETENESS_LABELS: Record<string, string> = {
  complete: 'Полные 12 мес.',
  complete_12_months: 'Полные 12 мес.',
  incomplete: 'Неполный год',
  partial: 'Частичный год',
  unavailable: 'Нет полных данных',
};

/** Вкладка ML-диагностики паспорта ОПС: Data Quality, Statistical Detector, Isolation Forest и аудит R01..R12. */
export function OfficeMlDiagnostics({ officeId }: { officeId: number }) {
  const query = useMlDiagnosticsOffice(officeId);

  if (query.isLoading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-16" />
        <Skeleton className="h-36" />
      </div>
    );
  }

  if (query.isError || !query.data) {
    return (
      <ErrorState
        title="Не удалось загрузить диагностику ML-конвейера"
        message={errorMessage(query.error)}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;
  const issues = data.data_quality_issues ?? [];
  const statRows = data.statistical_predictions ?? [];
  const ifRows = data.isolation_forest_predictions ?? [];
  const recs = data.recommendations ?? [];
  const baselines = data.economic_baselines ?? [];

  // Берём последний доступный период по каждому ресурсу отделения
  const latestByResource = new Map<string, string>();
  for (const row of statRows) {
    const prev = latestByResource.get(row.resource_code);
    if (!prev || row.period > prev) {
      latestByResource.set(row.resource_code, row.period);
    }
  }
  const ifIndex = new Map(ifRows.map((r) => [`${r.resource_code}:${r.period}`, r]));
  const latestSignals = [...latestByResource.entries()]
    .map(([resourceCode, period]) => {
      const stat = statRows.find((r) => r.resource_code === resourceCode && r.period === period);
      const forest = ifIndex.get(`${resourceCode}:${period}`);
      return { resourceCode, period, stat, forest };
    })
    .sort((a, b) => a.resourceCode.localeCompare(b.resourceCode));

  const errorIssues = issues.filter((i) => i.severity === 'ERROR');
  const warnIssues = issues.filter((i) => i.severity === 'WARNING');

  return (
    <div className="space-y-6">
      {/* 1. Контроль качества данных и 12-месячная база */}
      <section>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-bold text-post-black">1. Качество данных и годовая база (Data Quality)</h3>
          <Badge tone={errorIssues.length > 0 ? 'red' : warnIssues.length > 0 ? 'amber' : 'green'}>
            {errorIssues.length > 0
              ? `Ошибок данных: ${errorIssues.length}`
              : warnIssues.length > 0
                ? `Предупреждений: ${warnIssues.length}`
                : 'Ошибок данных не выявлено'}
          </Badge>
        </div>

        {issues.length > 0 && (
          <ul className="mt-2 space-y-1 rounded-xl bg-amber-50/70 p-3 text-xs text-amber-950">
            {issues.slice(0, 5).map((issue, idx) => (
              <li key={`${issue.issue_code}-${idx}`}>
                <b>{issue.period ? `${formatPeriod(issue.period)}: ` : ''}</b>
                {issue.message}
              </li>
            ))}
          </ul>
        )}

        {baselines.length > 0 && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-post-border text-post-metal">
                <tr>
                  <th className="py-2 pr-3 font-medium">Ресурс</th>
                  <th className="py-2 pr-3 font-medium">Полнота ряда</th>
                  <th className="py-2 pr-3 font-medium">Годовой объём</th>
                  <th className="py-2 font-medium">Подтверждённые затраты</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-post-border">
                {baselines.map((b) => {
                  const unit = b.unit ?? labelOf(RESOURCE_UNITS_SHORT, b.resource_code, '');
                  return (
                    <tr key={b.resource_code}>
                      <td className="py-2 pr-3 font-semibold text-post-black">
                        {labelOf(RESOURCE_LABELS, b.resource_code)}
                      </td>
                      <td className="py-2 pr-3 text-post-metal">
                        {COMPLETENESS_LABELS[b.baseline_completeness ?? ''] ?? 'Частичные данные'}
                      </td>
                      <td className="py-2 pr-3 tabular-nums text-post-black">
                        {b.baseline_consumption != null
                          ? `${formatDecimal(b.baseline_consumption, 1)} ${unit}`
                          : '—'}
                      </td>
                      <td className="py-2 font-semibold tabular-nums text-post-black">
                        {b.historical_cost_rub != null ? formatRub(b.historical_cost_rub) : '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 2. Двухконтурный детектор: Статистика + Ресурсный Isolation Forest */}
      <section className="border-t border-post-border pt-5">
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-xs font-bold text-post-black">
            2. Детекторы аномалий по ресурсам (Статистический + Isolation Forest)
          </h3>
          <span className="text-[11px] text-post-metal">
            Сверка по истории, сезонности, ГСОП и когорте сверстников
          </span>
        </div>

        {latestSignals.length === 0 ? (
          <p className="text-xs text-post-metal">Недостаточно показаний для расчёта моделей.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-post-border text-post-metal">
                <tr>
                  <th className="py-2 pr-3 font-medium">Ресурс</th>
                  <th className="py-2 pr-3 font-medium">Период</th>
                  <th className="py-2 pr-3 font-medium">Ожидаемо / перерасход</th>
                  <th className="py-2 pr-3 font-medium">Стат. модель</th>
                  <th className="py-2 font-medium">Isolation Forest</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-post-border">
                {latestSignals.map(({ resourceCode, period, stat, forest }) => {
                  const unit = labelOf(RESOURCE_UNITS_SHORT, resourceCode, '');
                  const statMeta = STAT_STATUS_LABELS[stat?.status ?? 'insufficient_data'] ?? {
                    label: 'Нет оценки',
                    tone: 'slate' as const,
                  };
                  const ifMeta = IF_STATUS_LABELS[forest?.status ?? 'insufficient_data'] ?? {
                    label: 'Нет оценки',
                    tone: 'slate' as const,
                  };
                  return (
                    <tr key={resourceCode}>
                      <td className="py-2.5 pr-3 font-semibold text-post-black">
                        {labelOf(RESOURCE_LABELS, resourceCode)}
                      </td>
                      <td className="py-2.5 pr-3 tabular-nums text-post-metal">{formatPeriod(period)}</td>
                      <td className="py-2.5 pr-3 tabular-nums text-post-black">
                        {stat?.expected_consumption != null ? (
                          <>
                            норма {formatDecimal(stat.expected_consumption, 1)} {unit}
                            {stat.status !== 'normal' &&
                              stat.estimated_excess_consumption != null &&
                              stat.estimated_excess_consumption >= 0.05 && (
                                <span className="ml-1 font-semibold text-rose-700">
                                  (+{formatDecimal(stat.estimated_excess_consumption, 1)} {unit})
                                </span>
                              )}
                          </>
                        ) : (
                          <span className="text-post-metal">—</span>
                        )}
                      </td>
                      <td className="py-2.5 pr-3">
                        <Badge tone={statMeta.tone}>
                          {statMeta.label}
                          {stat?.anomaly_score != null ? ` · ${formatDecimal(stat.anomaly_score, 2)}` : ''}
                        </Badge>
                      </td>
                      <td className="py-2.5">
                        <Badge tone={ifMeta.tone}>
                          {ifMeta.label}
                          {forest?.anomaly_score != null ? ` · ${formatDecimal(forest.anomaly_score, 2)}` : ''}
                        </Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 3. Каталог кандидатов энергоаудита R01..R12 */}
      <section className="border-t border-post-border pt-5">
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-xs font-bold text-post-black">
            3. Кандидаты инженерного обследования ({recs.length})
          </h3>
          <span className="text-[11px] text-post-metal">
            Чек-лист очной проверки R01–R12 до замеров на объекте (бюджетный ROI мер — во вкладке «Что если»)
          </span>
        </div>

        {recs.length === 0 ? (
          <p className="text-xs text-post-metal">Дополнительных проверок по каталогу мер не требуется.</p>
        ) : (
          <ul className="divide-y divide-post-border">
            {recs.map((rec) => {
              const appMeta = APPLICABILITY_LABELS[rec.applicability_status] ?? {
                label: 'Требует проверки',
                tone: 'amber' as const,
              };
              const targetLabels = rec.target_resources
                .map((code) => labelOf(RESOURCE_LABELS, code))
                .join(', ');
              return (
                <li key={rec.recommendation_id} className="space-y-1.5 py-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-semibold text-post-black">
                      {rec.catalog_id ? `${rec.catalog_id} · ` : ''}
                      {rec.title}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge>{REC_TYPE_LABELS[rec.recommendation_type] ?? rec.recommendation_type}</Badge>
                      <Badge tone={appMeta.tone}>{appMeta.label}</Badge>
                    </div>
                  </div>
                  {targetLabels && (
                    <div className="text-post-metal">Целевой контур: {targetLabels}</div>
                  )}
                  {rec.required_checks.length > 0 && (
                    <div className="text-post-black">
                      <span className="text-post-metal">Что проверить на объекте: </span>
                      {rec.required_checks.join(' ')}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
