import { useState, type ReactNode } from 'react';
import { ClipboardPlus, FileSpreadsheet, MessageSquareText, Printer, ShieldAlert } from 'lucide-react';
import { useAskAi } from '../ai/AiContext';
import { Link } from 'react-router-dom';
import { downloadAnomalyAct } from '../../api/client';
import type { AnomalyRecommendation, AnomalyStatusCode, MaintenanceTaskType } from '../../api/types';
import { useOffices } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { humanizeReasons, isAntifraud } from '../../lib/antifraud';
import { formatNumber, formatPeriod, formatRub, formatRuProse } from '../../lib/format';
import {
  ANOMALY_CODE_LABELS,
  DEPARTMENT_LABELS,
  RESOURCE_LABELS,
  RESOURCE_UNITS_SHORT,
  labelOf,
} from '../../lib/labels';
import { useRole } from '../../lib/role';
import { TaskFormModal } from '../forms/TaskFormModal';
import { AnomalyStatusBadge, SeverityBadge } from '../ui/Badges';
import { Button } from '../ui/Button';
import { useToast } from '../ui/Toast';
import { ActPreviewModal } from './ActPreviewModal';
import { AnomalyStatusModal } from './AnomalyStatusModal';

function suggestedTaskType(item: AnomalyRecommendation): MaintenanceTaskType {
  if (item.target_department === 'security') return 'maintenance';
  if (item.est_capex_rub && item.est_capex_rub > 0) return 'repair';
  return 'maintenance';
}

function MetricInline({ label, value, tone = 'text-post-black' }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <span className="inline-flex items-baseline gap-1">
      <span className="text-post-metal">{`${label}:`}</span>
      <b className={`tabular-nums ${tone}`}>{value}</b>
    </span>
  );
}

function MetricsStrip({ item }: { item: AnomalyRecommendation }) {
  const unit = RESOURCE_UNITS_SHORT[item.resource_code] ?? '';
  const withUnit = (formatted: string) => (unit ? `${formatted}\u00A0${unit}` : formatted);

  if (item.anomaly_code === 'antifraud_fast_closure') {
    return (
      <>
        <MetricInline label="Закрыто за" value={`${formatNumber(item.actual_value, 1)}\u00A0мин`} tone="text-rose-700" />
        <MetricInline label="Мин. норматив" value={`${formatNumber(item.expected_twin_value)}\u00A0мин`} />
        <MetricInline label="Стоимость работы" value={formatRub(item.potential_saving_rub_month)} />
      </>
    );
  }
  if (item.anomaly_code === 'antifraud_reading_tampering') {
    return (
      <>
        <MetricInline label="После правки" value={withUnit(formatNumber(item.actual_value, 1))} tone="text-rose-700" />
        <MetricInline label="Было" value={withUnit(formatNumber(item.expected_twin_value, 1))} />
        <MetricInline
          label="Занижение"
          value={item.overconsumption_pct > 0 ? `−${formatNumber(item.overconsumption_pct, 1)}%` : '—'}
        />
        <MetricInline label="Недоучёт/мес" value={formatRub(item.potential_saving_rub_month)} />
      </>
    );
  }
  if (item.anomaly_code === 'staff_microclimate_risk') {
    const valDigits = item.resource_code === 'heat' ? 2 : 1;
    return (
      <>
        <MetricInline label="Расход за месяц" value={withUnit(formatNumber(item.actual_value, valDigits))} />
        <MetricInline
          label="Ожидаемо после мер"
          value={withUnit(formatNumber(item.expected_twin_value, valDigits))}
          tone="text-emerald-700"
        />
        <MetricInline label="Потери в месяц" value={formatRub(item.potential_saving_rub_month)} />
        <MetricInline
          label="Вложения / окупаемость"
          value={`${formatRub(item.est_capex_rub ?? 0)}${item.payback_months ? ` (${formatNumber(item.payback_months, 1)} мес.)` : ''}`}
        />
      </>
    );
  }
  const valDigits = item.resource_code === 'heat' ? 2 : 1;
  return (
    <>
      <MetricInline label="Факт" value={withUnit(formatNumber(item.actual_value, valDigits))} tone="text-rose-700" />
      <MetricInline
        label="Эталон близнецов"
        value={withUnit(formatNumber(item.expected_twin_value, valDigits))}
        tone="text-emerald-700"
      />
      <MetricInline label="Потери в месяц" value={formatRub(item.potential_saving_rub_month)} />
      <MetricInline
        label="Вложения / окупаемость"
        value={`${formatRub(item.est_capex_rub ?? 0)}${item.payback_months ? ` (${formatNumber(item.payback_months, 1)} мес.)` : ''}`}
      />
    </>
  );
}

/** Плоская строка-инцидент в ленте без вложенных рамок-карточек. */
export function AnomalyCard({ item }: { item: AnomalyRecommendation }) {
  const { can, inScope } = useRole();
  const askAi = useAskAi();
  const toast = useToast();
  const offices = useOffices();
  const [taskOpen, setTaskOpen] = useState(false);
  const [actPreviewOpen, setActPreviewOpen] = useState(false);
  const [target, setTarget] = useState<AnomalyStatusCode | null>(null);
  const antifraud = isAntifraud(item.anomaly_code);

  const office = offices.data?.find((o) => o.id === item.office_id);
  const active = item.status === 'open' || item.status === 'in_progress';
  const manageable = active && can('anomaly:manage') && (!office || inScope(office));

  const openPrintAct = () => {
    setActPreviewOpen(true);
  };

  const downloadExcelAct = () => {
    downloadAnomalyAct(item.id, 'xlsx').catch((err: unknown) =>
      toast.error(errorMessage(err, 'Не удалось скачать Акт Excel')),
    );
  };

  return (
    <article className={`py-5 ${antifraud ? 'rounded-xl bg-rose-50/40 px-4 my-2' : ''}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[15px] font-bold text-post-black">
          <Link to={`/offices/${item.office_id}`} className="hover:text-post-navy hover:underline">
            {item.office_name}
          </Link>{' '}
          {antifraud ? (
            <span className="font-semibold text-rose-800">· {labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}</span>
          ) : item.anomaly_code === 'staff_microclimate_risk' ? (
            <span className="font-normal text-post-metal">
              · Отклонение микроклимата от СанПиН ({labelOf(RESOURCE_LABELS, item.resource_code)})
            </span>
          ) : (
            <span className="font-normal text-post-metal">
              · {labelOf(RESOURCE_LABELS, item.resource_code)}: +{formatNumber(item.overconsumption_pct, 1)}% к эталону
            </span>
          )}
        </div>
        {antifraud ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2.5 py-0.5 text-xs font-semibold text-white">
            <ShieldAlert className="h-3.5 w-3.5" />
            Проверка СБ
          </span>
        ) : (
          <span className="text-xs font-bold tabular-nums text-emerald-700">
            Экономия: {formatRub(item.potential_saving_rub_year)}/год
          </span>
        )}
      </div>

      <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
        <span className="inline-flex items-center gap-1.5">
          <SeverityBadge value={item.severity} />
          <AnomalyStatusBadge value={item.status} />
        </span>
        {!antifraud && (
          <span className="text-post-metal">{labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}</span>
        )}
        <span className="text-post-metal">{formatPeriod(item.period)}</span>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-1.5 text-xs">
        <MetricsStrip item={item} />
      </div>

      <p className="mt-2.5 break-words text-sm leading-relaxed text-post-black">
        {formatRuProse(humanizeReasons(item.explanation_ru))}
      </p>
      <p className="mt-1.5 text-xs leading-relaxed text-post-metal">
        <strong className="font-semibold text-post-black">
          {DEPARTMENT_LABELS[item.target_department]}:
        </strong>{' '}
        {formatRuProse(item.recommended_action_ru)}
      </p>

      <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {manageable && item.status === 'open' && (
            <Button size="sm" onClick={() => setTarget('in_progress')}>
              Взять в работу
            </Button>
          )}
          {manageable && (
            <>
              <Button variant="success" size="sm" onClick={() => setTarget('resolved')}>
                Устранена
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setTarget('false_positive')}>
                Ложное срабатывание
              </Button>
            </>
          )}
          {!manageable && active && can('maintenance:create') && (!office || inScope(office)) && (
            <Button
              variant="secondary"
              size="sm"
              icon={<ClipboardPlus className="h-3.5 w-3.5" />}
              onClick={() => setTaskOpen(true)}
            >
              Создать задачу в журнале
            </Button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {!antifraud && (
            <>
              <Button
                variant="secondary"
                size="sm"
                icon={<Printer className="h-3.5 w-3.5" />}
                onClick={openPrintAct}
                title="Открыть печатную форму Акта осмотра / претензии в ТСО или УК"
              >
                Печатный Акт
              </Button>
              <Button
                variant="ghost"
                size="sm"
                icon={<FileSpreadsheet className="h-3.5 w-3.5" />}
                onClick={downloadExcelAct}
              >
                Excel
              </Button>
            </>
          )}
          <Button
            variant="ghost"
            size="sm"
            icon={<MessageSquareText className="h-3.5 w-3.5" />}
            onClick={() =>
              askAi(
                `Почему в ОПС ${item.postal_code} выявлено «${labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}» и что делать?`,
                item.office_id,
              )
            }
          >
            Разбор
          </Button>
        </div>
      </div>

      {target && (
        <AnomalyStatusModal
          item={item}
          target={target}
          suggestedTaskType={suggestedTaskType(item)}
          onClose={() => setTarget(null)}
        />
      )}

      {actPreviewOpen && (
        <ActPreviewModal item={item} onClose={() => setActPreviewOpen(false)} />
      )}

      {taskOpen && (
        <TaskFormModal
          onClose={() => setTaskOpen(false)}
          defaults={{
            office_id: item.office_id,
            task_type: suggestedTaskType(item),
            title: `${labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}: ${item.recommended_action_ru}`.slice(0, 190),
            notes: humanizeReasons(item.explanation_ru),
            linked_anomaly_id: item.id,
          }}
        />
      )}
    </article>
  );
}
