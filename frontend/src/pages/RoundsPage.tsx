import { useEffect, useState } from 'react';
import { PageHeader } from '../components/layout/PageHeader';
import { CompleteTaskButton } from '../components/maintenance/CompleteTaskButton';
import { isOverdue } from '../components/maintenance/RemindersPanel';
import { MeterRoundCard } from '../components/rounds/MeterRoundCard';
import { TaskStatusBadge } from '../components/ui/Badges';
import { Card } from '../components/ui/Card';
import { OptionSelect } from '../components/ui/Controls';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useMaintenanceTasks, useOffice, useOffices, useReadings } from '../hooks/queries';
import { daysBetween, todayIso } from '../lib/dates';
import { errorMessage } from '../lib/errors';
import { cleanTaskTitle, formatDate, formatPeriodAccusative } from '../lib/format';
import { TASK_TYPE_LABELS, labelOf } from '../lib/labels';
import { currentPeriod } from '../lib/periods';
import { useRole } from '../lib/role';

const STORAGE_KEY = 'energopassport_round_office';

function readStoredOffice(): number | undefined {
  try {
    const value = Number(window.localStorage.getItem(STORAGE_KEY));
    return value > 0 ? value : undefined;
  } catch {
    return undefined;
  }
}

/** Мобильный сценарий сотрудника: обойти счётчики своего отделения и отметить работы. */
export function RoundsPage() {
  const { user, inScope } = useRole();
  const offices = useOffices();
  const [officeId, setOfficeId] = useState<number | undefined>(readStoredOffice);

  // После входа по паролю подставляем отделение сотрудника, если ничего не выбрано
  useEffect(() => {
    if (officeId === undefined && user?.office_id) {
      setOfficeId(user.office_id);
    }
  }, [officeId, user]);

  const office = useOffice(officeId);
  const readings = useReadings(officeId !== undefined ? { office_id: officeId } : undefined, officeId !== undefined);
  const tasks = useMaintenanceTasks(officeId !== undefined ? { office_id: officeId } : undefined);

  const chooseOffice = (text: string) => {
    const id = text === '' ? undefined : Number(text);
    setOfficeId(id);
    try {
      window.localStorage.setItem(STORAGE_KEY, id ? String(id) : '');
    } catch {
      // не критично: выбор просто не запомнится
    }
  };

  const meters = office.data?.meters ?? [];
  const month = currentPeriod();
  const latestByMeter = new Map(
    meters.map((meter) => [
      meter.id,
      (readings.data ?? [])
        .filter((r) => r.meter_id === meter.id)
        .sort((a, b) => b.period.localeCompare(a.period))[0],
    ]),
  );
  const done = meters.filter((m) => (latestByMeter.get(m.id)?.period ?? '') >= month).length;

  const today = todayIso();
  const openTasks =
    officeId === undefined
      ? []
      : (tasks.data ?? [])
          .filter((t) => t.status !== 'done' && daysBetween(today, t.scheduled_date) <= 14)
          .sort((a, b) => a.scheduled_date.localeCompare(b.scheduled_date));

  return (
    <div className="space-y-5">
      <PageHeader
        onRefresh={() => {
          void office.refetch();
          void readings.refetch();
          void tasks.refetch();
        }}
        refreshing={office.isFetching || readings.isFetching || tasks.isFetching}
      />

      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-12">
        <div className="space-y-4 lg:col-span-7">
          <Card padding="sm">
            <label className="block text-xs font-semibold text-slate-700">
              Отделение почтовой связи
              <OptionSelect
                className="mt-1 !py-2.5 text-sm"
                placeholder="Выберите отделение"
                value={officeId === undefined ? '' : String(officeId)}
                options={(offices.data ?? []).filter(inScope).map((o) => ({
                  value: String(o.id),
                  label: `${o.postal_code} — ${o.name}`,
                }))}
                onChange={(e) => chooseOffice(e.target.value)}
              />
            </label>
            {officeId !== undefined && meters.length > 0 && (
              <div className="mt-3">
                <div className="flex justify-between gap-2 text-xs text-slate-600">
                  <span>Показания за {formatPeriodAccusative(month)}:</span>
                  <b>
                    {done} из {meters.length}
                  </b>
                </div>
                <div className="mt-1 h-2 overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full rounded-full bg-emerald-500 transition-all"
                    style={{ width: `${(done / meters.length) * 100}%` }}
                  />
                </div>
              </div>
            )}
          </Card>

          {office.isError && (
            <ErrorState message={errorMessage(office.error)} onRetry={() => void office.refetch()} />
          )}

          {officeId === undefined && (
            <Card>
              <EmptyState
                title="Отделение ещё не выбрано"
                description="Укажите своё ОПС в списке выше — отобразятся приборы учёта для фотофиксации и ближайшие задачи. Выбор сохранится на устройстве."
              />
            </Card>
          )}

          {officeId !== undefined && (office.isLoading || readings.isLoading) && <Skeleton className="h-56" />}

          {!readings.isLoading && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {meters.map((meter) => (
                <MeterRoundCard
                  key={`${officeId}-${meter.id}`}
                  meter={meter}
                  latest={latestByMeter.get(meter.id)}
                />
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-5">
          {officeId !== undefined && (
            <Card padding="sm">
              <h2 className="text-sm font-bold text-post-navy">Работы: просроченные и на 14 дней</h2>
              <ul className="mt-2 divide-y divide-slate-100">
                {openTasks.map((task) => (
                  <li key={task.id} className="space-y-2 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-semibold text-slate-900">
                          {cleanTaskTitle(task.title, task.postal_code)}
                        </div>
                        <div className="text-xs text-slate-500">
                          {labelOf(TASK_TYPE_LABELS, task.task_type)} · {formatDate(task.scheduled_date)}
                        </div>
                      </div>
                      <TaskStatusBadge value={isOverdue(task, today) ? 'overdue' : task.status} />
                    </div>
                    <CompleteTaskButton task={task} size="md" />
                  </li>
                ))}
              </ul>
              {!tasks.isLoading && openTasks.length === 0 && (
                <p className="py-3 text-xs text-slate-500">Срочных работ по отделению нет.</p>
              )}
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
