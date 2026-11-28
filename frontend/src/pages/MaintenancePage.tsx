import { useMemo, useState } from 'react';
import { Gauge, Plus } from 'lucide-react';
import type { MaintenanceTaskType } from '../api/types';
import { TaskFormModal } from '../components/forms/TaskFormModal';
import { PageHeader } from '../components/layout/PageHeader';
import { CompleteTaskButton } from '../components/maintenance/CompleteTaskButton';
import { RemindersPanel, isOverdue } from '../components/maintenance/RemindersPanel';
import { TaskStatusBadge } from '../components/ui/Badges';
import { Button } from '../components/ui/Button';
import { CardTitle } from '../components/ui/Card';
import { OptionSelect, optionsFromMap } from '../components/ui/Controls';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useCheckVerifications, useMaintenanceTasks } from '../hooks/queries';
import { todayIso } from '../lib/dates';
import { errorMessage } from '../lib/errors';
import { cleanDisplayText, cleanTaskTitle, formatDate } from '../lib/format';
import { TASK_TYPE_LABELS, labelOf } from '../lib/labels';
import { useRole } from '../lib/role';
import { useToast } from '../components/ui/Toast';

/** Горизонт проверки поверок приборов учёта, дней. */
const VERIFICATION_DAYS = 30;

type StatusFilter = 'open' | 'overdue' | 'done' | 'all';

const STATUS_FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'open', label: 'Не выполнено' },
  { key: 'overdue', label: 'Просрочено' },
  { key: 'done', label: 'Выполнено' },
  { key: 'all', label: 'Все' },
];

export function MaintenancePage() {
  const { can } = useRole();
  const tasks = useMaintenanceTasks();
  const [createOpen, setCreateOpen] = useState(false);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('open');
  const [typeFilter, setTypeFilter] = useState<'' | MaintenanceTaskType>('');
  const toast = useToast();
  const verification = useCheckVerifications();

  const all = useMemo(() => tasks.data ?? [], [tasks.data]);
  // Уборка не относится к энергохозяйству: она видна только по явному выбору в фильтре
  const core = useMemo(() => all.filter((task) => task.task_type !== 'cleaning'), [all]);
  const today = todayIso();

  const visible = useMemo(
    () =>
      (typeFilter === 'cleaning' ? all : core)
        .filter((task) => {
          if (typeFilter && task.task_type !== typeFilter) return false;
          if (statusFilter === 'open') return task.status !== 'done';
          if (statusFilter === 'overdue') return task.status !== 'done' && isOverdue(task, today);
          if (statusFilter === 'done') return task.status === 'done';
          return true;
        })
        .sort((a, b) => a.scheduled_date.localeCompare(b.scheduled_date)),
    [all, core, statusFilter, typeFilter, today],
  );

  const runVerificationCheck = () =>
    verification.mutate(VERIFICATION_DAYS, {
      onError: (err) => toast.error(errorMessage(err, 'Не удалось проверить сроки поверки')),
    });
  const checked = verification.data;

  return (
    <div className="space-y-6">
      <PageHeader
        onRefresh={() => void tasks.refetch()}
        refreshing={tasks.isFetching}
        actions={
          <>
            {can('verification:check') && (
              <Button
                variant="secondary"
                size="sm"
                icon={<Gauge className="h-4 w-4" />}
                loading={verification.isPending}
                onClick={runVerificationCheck}
              >
                Проверить сроки поверки
              </Button>
            )}
            {can('maintenance:create') && (
              <Button size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setCreateOpen(true)}>
                Запланировать работу
              </Button>
            )}
          </>
        }
      />

      {checked && (
        <div
          role="status"
          className="rounded-xl border border-blue-200 bg-post-light p-3 text-sm text-post-navy"
        >
          Проверено приборов учёта: <b>{checked.checked_meters_count}</b>. Поверка истекает в
          ближайшие {checked.days_ahead} дней: <b>{checked.expiring_meters_count}</b>, уже
          просрочена: <b>{checked.overdue_meters_count}</b>. Новых напоминаний в журнале:{' '}
          <b>{checked.created_tasks_count}</b>, обновлено: <b>{checked.updated_tasks_count}</b>.
        </div>
      )}

      {createOpen && <TaskFormModal onClose={() => setCreateOpen(false)} />}

      {tasks.isError && (
        <ErrorState message={errorMessage(tasks.error)} onRetry={() => void tasks.refetch()} />
      )}

      {tasks.isLoading ? <Skeleton className="h-32" /> : <RemindersPanel tasks={core} />}

      <section>
        <CardTitle hint="Уборка вынесена из общего энергожурнала: выберите её при необходимости в фильтре справа">
          План-график ремонтов, планового ТО и поверок
        </CardTitle>

        <div className="mb-2 flex flex-wrap items-center gap-2 border-b border-post-border pb-3">
          {STATUS_FILTERS.map((filter) => (
            <button
              key={filter.key}
              type="button"
              aria-pressed={statusFilter === filter.key}
              onClick={() => setStatusFilter(filter.key)}
              className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                statusFilter === filter.key
                  ? 'bg-post-black text-white'
                  : 'bg-post-surface text-post-metal hover:bg-[#E4E6F5] hover:text-post-black'
              }`}
            >
              {filter.label}
            </button>
          ))}
          <div className="ml-auto w-full sm:w-52">
            <OptionSelect
              aria-label="Вид работы"
              placeholder="Ремонты, ТО и поверки"
              value={typeFilter}
              options={optionsFromMap(TASK_TYPE_LABELS)}
              onChange={(e) => setTypeFilter(e.target.value as '' | MaintenanceTaskType)}
              className="!py-1.5 text-xs"
            />
          </div>
        </div>

        <div className="divide-y divide-post-border">
          {tasks.isLoading &&
            Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="my-2 h-14" />)}

          {visible.map((task) => (
            <div
              key={task.id}
              className="flex flex-wrap items-center justify-between gap-3 py-3.5"
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-post-surface px-2 py-0.5 text-xs font-semibold text-post-black">
                    ОПС {task.postal_code}
                  </span>
                  <span className="text-sm font-semibold text-post-black">
                    {cleanTaskTitle(task.title, task.postal_code)}
                  </span>
                </div>
                <div className="mt-1 text-xs text-post-metal">
                  {labelOf(TASK_TYPE_LABELS, task.task_type)} · План: {formatDate(task.scheduled_date)}
                  {task.completed_date && <> · Выполнено: {formatDate(task.completed_date)}</>} ·
                  Подрядчик: {cleanDisplayText(task.contractor_name) || 'Собственная служба'}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <TaskStatusBadge
                  value={task.status !== 'done' && isOverdue(task, today) ? 'overdue' : task.status}
                />
                {task.status !== 'done' && <CompleteTaskButton task={task} />}
              </div>
            </div>
          ))}

          {!tasks.isLoading && !tasks.isError && visible.length === 0 && (
            <div className="py-6">
              <EmptyState title="По выбранным условиям работ нет" />
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
