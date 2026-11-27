import { useState, type ReactNode } from 'react';
import { ClipboardPlus, FileDown, MessageSquareText, ShieldAlert } from 'lucide-react';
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
  labelOf,
} from '../../lib/labels';
import { useRole } from '../../lib/role';
import { TaskFormModal } from '../forms/TaskFormModal';
import { AnomalyStatusBadge, SeverityBadge } from '../ui/Badges';
import { Button } from '../ui/Button';
import { useToast } from '../ui/Toast';
import { AnomalyStatusModal } from './AnomalyStatusModal';

/** Какой вид работы предлагать по аномалии: проверка узла учёта, ремонт или ТО. */
function suggestedTaskType(item: AnomalyRecommendation): MaintenanceTaskType {
  if (item.target_department === 'security') return 'maintenance';
  if (item.est_capex_rub && item.est_capex_rub > 0) return 'repair';
  return 'maintenance';
}

function Metric({ label, value, tone = '' }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="rounded-lg bg-white px-2.5 py-1.5">
      <div className="text-[11px] text-slate-500">{label}</div>
      <div className={`font-bold ${tone}`}>{value}</div>
    </div>
  );
}

/** Цифры карточки: у перерасхода, правки показаний и быстрого закрытия работ они значат разное. */
function Metrics({ item }: { item: AnomalyRecommendation }) {
  if (item.anomaly_code === 'antifraud_fast_closure') {
    return (
      <>
        <Metric label="Закрыто за" value={`${formatNumber(item.actual_value, 1)} мин`} tone="text-rose-700" />
        <Metric label="Минимальный норматив" value={`${formatNumber(item.expected_twin_value)} мин`} />
        <Metric label="Стоимость работы" value={formatRub(item.potential_saving_rub_month)} />
      </>
    );
  }
  if (item.anomaly_code === 'antifraud_reading_tampering') {
    return (
      <>
        <Metric label="Расход после правки" value={formatNumber(item.actual_value, 1)} tone="text-rose-700" />
        <Metric label="Было или обычно" value={formatNumber(item.expected_twin_value, 1)} />
        <Metric
          label="Занижение расхода"
          value={item.overconsumption_pct > 0 ? `−${formatNumber(item.overconsumption_pct, 1)}%` : '—'}
        />
        <Metric label="Возможный недоучёт в месяц" value={formatRub(item.potential_saving_rub_month)} />
      </>
    );
  }
  const valDigits = item.resource_code === 'heat' ? 2 : 1;
  return (
    <>
      <Metric label="Факт" value={formatNumber(item.actual_value, valDigits)} tone="text-rose-700" />
      <Metric label="Эталон близнецов" value={formatNumber(item.expected_twin_value, valDigits)} tone="text-emerald-700" />
      <Metric label="Потери в месяц" value={formatRub(item.potential_saving_rub_month)} />
      <Metric
        label="Вложения / окупаемость"
        value={`${formatRub(item.est_capex_rub ?? 0)}${item.payback_months ? ` / ${formatNumber(item.payback_months, 1)} мес.` : ''}`}
      />
    </>
  );
}

/** Карточка аномалии: что случилось, почему, что делать и сколько это стоит в рублях. */
export function AnomalyCard({ item }: { item: AnomalyRecommendation }) {
  const { can, inScope } = useRole();
  const askAi = useAskAi();
  const toast = useToast();
  const offices = useOffices();
  const [taskOpen, setTaskOpen] = useState(false);
  const [target, setTarget] = useState<AnomalyStatusCode | null>(null);
  const antifraud = isAntifraud(item.anomaly_code);

  const office = offices.data?.find((o) => o.id === item.office_id);
  const active = item.status === 'open' || item.status === 'in_progress';
  const manageable = active && can('anomaly:manage') && (!office || inScope(office));

  const downloadAct = (format: 'html' | 'xlsx') => {
    downloadAnomalyAct(item.id, format).catch((err: unknown) =>
      toast.error(errorMessage(err, 'Не удалось скачать Акт')),
    );
  };

  return (
    <div
      className={`rounded-xl border p-4 ${
        antifraud ? 'border-rose-300 bg-rose-50/50' : 'border-slate-200 bg-post-surface'
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="font-semibold text-post-navy">
          <Link to={`/offices/${item.office_id}`} className="hover:underline">
            {item.office_name}
          </Link>{' '}
          {antifraud ? (
            <>• {labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}</>
          ) : (
            <>
              • {labelOf(RESOURCE_LABELS, item.resource_code)}: +{formatNumber(item.overconsumption_pct, 1)}% к эталону
            </>
          )}
        </div>
        {antifraud ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2.5 py-0.5 text-xs font-bold text-white">
            <ShieldAlert className="h-3.5 w-3.5" />
            Проверка СБ
          </span>
        ) : (
          <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-bold text-emerald-800">
            Эффект: {formatRub(item.potential_saving_rub_year)} / год
          </span>
        )}
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        <SeverityBadge value={item.severity} />
        <AnomalyStatusBadge value={item.status} />
        {!antifraud && (
          <span className="text-slate-500">{labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}</span>
        )}
        <span className="text-slate-400">• {formatPeriod(item.period)}</span>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
        <Metrics item={item} />
      </div>

      <p className="mt-3 break-words text-sm text-slate-700">
        {formatRuProse(humanizeReasons(item.explanation_ru))}
      </p>
      <p className="mt-1 text-xs font-medium text-post-blue">
        Рекомендация ({DEPARTMENT_LABELS[item.target_department]}): {formatRuProse(item.recommended_action_ru)}
      </p>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 pt-3">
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
        <div className="flex flex-wrap items-center gap-2">
          {!antifraud && (
            <>
              <Button
                variant="secondary"
                size="sm"
                icon={<FileDown className="h-3.5 w-3.5" />}
                onClick={() => downloadAct('html')}
                title="Печатный Акт осмотра или претензии в ТСО / УК"
              >
                Акт (HTML)
              </Button>
              <Button variant="ghost" size="sm" onClick={() => downloadAct('xlsx')}>
                Акт (Excel)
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
    </div>
  );
}
