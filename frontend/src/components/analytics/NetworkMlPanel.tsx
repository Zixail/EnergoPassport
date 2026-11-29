import { Link } from 'react-router-dom';
import { useMlDiagnosticsSummary } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { formatNumber } from '../../lib/format';
import { RESOURCE_LABELS, labelOf } from '../../lib/labels';
import { Badge } from '../ui/Badges';
import { CardTitle, StatCard } from '../ui/Card';
import { ErrorState, Skeleton } from '../ui/States';

const MODULE_LABELS: Record<string, string> = {
  data_quality: 'Контроль качества данных (Data Quality)',
  feature_engineering: 'Расчёт климатических и удельных признаков',
  statistical_detector: 'Многоканальный статистический детектор',
  isolation_forest: 'Ресурсный Isolation Forest (directional)',
  economic_data: 'Историческая база и тарифная сверка',
  recommendations: 'Матрица применимости мер R01–R12',
};

const REC_GROUP_LABELS: Record<string, string> = {
  diagnostic: 'Инструментальная диагностика',
  operational: 'Операционные меры (без стройки)',
  investment: 'Инвестиционные меры модернизации',
};

/** Сводная панель единого ML-конвейера по всей сети ОПС (на экране «Аномалии и меры»). */
export function NetworkMlPanel() {
  const query = useMlDiagnosticsSummary();

  if (query.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-24" />
        <Skeleton className="h-56" />
      </div>
    );
  }

  if (query.isError || !query.data) {
    return (
      <ErrorState
        title="Не удалось загрузить сводку ML-конвейера"
        message={errorMessage(query.error)}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;
  const dq = data.data_quality_summary;
  const errorsCount = dq?.issues_by_severity?.ERROR ?? 0;
  const eligiblePct = dq?.eligible_fraction != null ? dq.eligible_fraction * 100 : 100;
  const completenessPct = dq?.series_completeness != null ? dq.series_completeness * 100 : 100;

  const statRows = data.statistical_by_resource_status ?? [];
  const ifRows = data.isolation_forest_by_resource_status ?? [];
  const recRows = data.recommendations_by_type_applicability ?? [];

  const resources = Array.from(
    new Set([...statRows.map((r) => r.resource_code), ...ifRows.map((r) => r.resource_code)]),
  ).sort();

  const countFor = (
    rows: Array<{ resource_code: string; status: string; count: number }>,
    resource: string,
    status: string,
  ) => rows.find((r) => r.resource_code === resource && r.status === status)?.count ?? 0;

  return (
    <div className="space-y-8">
      <section className="border-y border-post-border py-5">
        <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4 xl:gap-0 xl:divide-x xl:divide-post-border">
          <div className="xl:pr-6">
            <StatCard
              tone="blue"
              label="Проверено наблюдений"
              value={formatNumber(dq?.checked_readings ?? data.observation_count ?? 0)}
              hint={`Объектов в расчёте: ${formatNumber(data.office_count ?? 0)}`}
            />
          </div>
          <div className="xl:px-6">
            <StatCard
              tone={errorsCount === 0 ? 'green' : 'red'}
              label="Допущено в ML без ошибок"
              value={`${formatNumber(eligiblePct, 1)}%`}
              hint={`Критических ошибок данных: ${errorsCount} · карантин: ${dq?.quarantined_readings ?? 0}`}
            />
          </div>
          <div className="xl:px-6">
            <StatCard
              label="Непрерывность временных рядов"
              value={`${formatNumber(completenessPct, 1)}%`}
              hint="Полнота помесячной истории активных счётчиков"
            />
          </div>
          <div className="xl:pl-6">
            <StatCard
              label="Кандидаты обследования R01–R12"
              value={formatNumber(recRows.reduce((s, r) => s + r.count, 0))}
              hint="Детальный разбор доступен в паспорте каждого ОПС"
            />
          </div>
        </div>
      </section>

      {/* Сравнительная матрица двух независимых детекторов по видам ресурсов */}
      <section>
        <CardTitle hint="Статистический детектор проверяет 4 канала нормы (история, сезон, ГСОП, когорта); Isolation Forest ищет многомерную нетипичность признаков">
          Сводка срабатываний детекторов по контурам ресурсов
        </CardTitle>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-post-border text-post-metal">
              <tr>
                <th className="py-2.5 pr-3 font-medium">Контур ресурса</th>
                <th className="py-2.5 pr-3 font-medium">Стат. модель: норма</th>
                <th className="py-2.5 pr-3 font-medium">Стат. модель: подозрительно</th>
                <th className="py-2.5 pr-3 font-medium">Стат. модель: отклонение</th>
                <th className="py-2.5 pr-3 font-medium">Isolation Forest: норма</th>
                <th className="py-2.5 font-medium">Isolation Forest: кандидат</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-post-border">
              {resources.map((res) => {
                const statNormal = countFor(statRows, res, 'normal');
                const statSusp = countFor(statRows, res, 'suspicious');
                const statAnom = countFor(statRows, res, 'anomaly');
                const ifNormal = countFor(ifRows, res, 'normal');
                const ifAnom = countFor(ifRows, res, 'anomaly');
                return (
                  <tr key={res}>
                    <td className="py-2.5 pr-3 font-semibold text-post-black">
                      {labelOf(RESOURCE_LABELS, res)}
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums text-post-metal">{formatNumber(statNormal)}</td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {statSusp > 0 ? (
                        <Badge tone="amber">{formatNumber(statSusp)}</Badge>
                      ) : (
                        <span className="text-post-metal">0</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums">
                      {statAnom > 0 ? (
                        <Badge tone="red">{formatNumber(statAnom)}</Badge>
                      ) : (
                        <span className="text-post-metal">0</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-3 tabular-nums text-post-metal">{formatNumber(ifNormal)}</td>
                    <td className="py-2.5 tabular-nums">
                      {ifAnom > 0 ? (
                        <Badge tone="blue">{formatNumber(ifAnom)}</Badge>
                      ) : (
                        <span className="text-post-metal">0</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Статусы стадий конвейера и распределение рекомендаций */}
      <section className="grid grid-cols-1 gap-8 border-t border-post-border pt-6 lg:grid-cols-2">
        <div>
          <CardTitle hint="Все стадии исполняются изолированно без подстановки вымышленных нулей при пропусках">
            Статус модулей аналитического ядра
          </CardTitle>
          <ul className="divide-y divide-post-border text-xs">
            {Object.entries(MODULE_LABELS).map(([key, title]) => {
              const st = data.module_status[key]?.status ?? 'unavailable';
              return (
                <li key={key} className="flex items-center justify-between gap-3 py-2.5">
                  <span className="font-medium text-post-black">{title}</span>
                  <Badge tone={st === 'ok' ? 'green' : st === 'partial' ? 'amber' : 'slate'}>
                    {st === 'ok' ? 'Активен' : st === 'partial' ? 'Частично' : 'Ожидание данных'}
                  </Badge>
                </li>
              );
            })}
          </ul>
        </div>

        <div>
          <CardTitle
            hint="Откройте любое отделение в разделе «Паспорта объектов» → вкладка «ML-диагностика»"
            actions={
              <Link to="/offices" className="text-xs font-semibold text-post-blue hover:underline">
                Перейти к паспортам →
              </Link>
            }
          >
            Кандидаты инженерного аудита (каталог R01–R12)
          </CardTitle>
          <ul className="divide-y divide-post-border text-xs">
            {recRows.map((row) => (
              <li
                key={`${row.recommendation_type}-${row.applicability_status}`}
                className="flex items-center justify-between gap-3 py-2.5"
              >
                <span className="font-medium text-post-black">
                  {REC_GROUP_LABELS[row.recommendation_type] ?? row.recommendation_type}
                </span>
                <span className="font-semibold tabular-nums text-post-navy">
                  {formatNumber(row.count)} рек.
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-[11px] text-post-metal">
            Каталог R01–R12 формирует чек-лист очной инструментальной проверки АХД/СБ (без дозамерной экстраполяции рублёвого ROI, который рассчитывается отдельно в нормативном симуляторе «Что если» ниже).
          </p>
        </div>
      </section>
    </div>
  );
}
