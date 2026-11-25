import { useMemo, useState } from 'react';
import { CheckCircle2, Plus } from 'lucide-react';
import type { MaintenanceTask, MaintenanceTaskType } from '../api/types';
import { TaskFormModal } from '../components/forms/TaskFormModal';
import { PageHeader } from '../components/layout/PageHeader';
import { MonthCalendar } from '../components/maintenance/MonthCalendar';
import { RemindersPanel, isOverdue } from '../components/maintenance/RemindersPanel';
import { TaskStatusBadge } from '../components/ui/Badges';
import { Button } from '../components/ui/Button';
import { Card, CardTitle } from '../components/ui/Card';
import { OptionSelect, optionsFromMap } from '../components/ui/Controls';
import { Modal } from '../components/ui/Modal';
import { MIN_REPAIR_MINUTES } from '../lib/antifraud';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useToast } from '../components/ui/Toast';
import { useMaintenanceTasks, useUpdateTask } from '../hooks/queries';
import { todayIso } from '../lib/dates';
import { errorMessage } from '../lib/errors';
import { formatDate } from '../lib/format';
import { TASK_TYPE_LABELS, labelOf } from '../lib/labels';
import { useRole } from '../lib/role';

type StatusFilter = 'open' | 'overdue' | 'done' | 'all';

const STATUS_FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'open', label: 'Не выполнено' },
  { key: 'overdue', label: 'Просрочено' },
  { key: 'done', label: 'Выполнено' },
  { key: 'all', label: 'Все' },
];

export function MaintenancePage() {
  const { can } = useRole();
  const toast = useToast();
  const tasks = useMaintenanceTasks();
  const updateTask = useUpdateTask();
  const [createOpen, setCreateOpen] = useState(false);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('open');
  const [typeFilter, setTypeFilter] = useState<'' | MaintenanceTaskType>('');
  const [confirmTask, setConfirmTask] = useState<MaintenanceTask | null>(null);

  const all = useMemo(() => tasks.data ?? [], [tasks.data]);
  const canComplete = can('maintenance:update');
  const today = todayIso();

  const visible = useMemo(
    () =>
      all
        .filter((task) => {
          if (typeFilter && task.task_type !== typeFilter) return false;
          if (statusFilter === 'open') return task.status !== 'done';
          if (statusFilter === 'overdue') return task.status !== 'done' && isOverdue(task, today);
          if (statusFilter === 'done') return task.status === 'done';
          return true;
        })
        .sort((a, b) => a.scheduled_date.localeCompare(b.scheduled_date)),
    [all, statusFilter, typeFilter, today],
  );

  // Ремонты и работы по аномалиям, закрытые слишком быстро, бэкенд фиксирует для СБ (AF-2)
  const requestDone = (task: MaintenanceTask) => {
    if (task.task_type === 'repair' || task.linked_anomaly_id) {
      setConfirmTask(task);
    } else {
      markDone(task.id);
    }
  };

  const markDone = (taskId: number) => {
    setConfirmTask(null);
    updateTask.mutate(
      { taskId, payload: { status: 'done', completed_date: today } },
      {
        onSuccess: () => toast.success('Работа отмечена выполненной'),
        onError: (err) => toast.error(errorMessage(err, 'Не удалось обновить статус задачи')),
      },
    );
  };

  return (
    <div className="space-y-6">
      <PageHeader
        onRefresh={() => void tasks.refetch()}
        refreshing={tasks.isFetching}
        actions={
          can('maintenance:create') && (
            <Button size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setCreateOpen(true)}>
              Запланировать работу
            </Button>
          )
        }
      />

      {createOpen && <TaskFormModal onClose={() => setCreateOpen(false)} />}

      <Modal
        open={confirmTask !== null}
        title="Подтвердите выполнение"
        onClose={() => setConfirmTask(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmTask(null)}>
              Отмена
            </Button>
            <Button onClick={() => confirmTask && markDone(confirmTask.id)}>Работа выполнена</Button>
          </>
        }
      >
        <p className="text-sm text-slate-700">
          <b>
            ОПС {confirmTask?.postal_code}: {confirmTask?.title}
          </b>
        </p>
        <p className="mt-2 text-sm text-slate-600">
          Ремонты и работы по аномалиям, закрытые раньше чем через {MIN_REPAIR_MINUTES} минут после
          создания, считаются подозрительными: система запишет это в журнал и передаст службе
          безопасности. Отмечайте только фактически выполненные работы.
        </p>
      </Modal>

      {tasks.isError && (
        <ErrorState message={errorMessage(tasks.error)} onRetry={() => void tasks.refetch()} />
      )}

      {tasks.isLoading ? <Skeleton className="h-32" /> : <RemindersPanel tasks={all} />}

      <MonthCalendar tasks={all} />

      <Card>
        <CardTitle>План-график уборок, планового ТО, поверок счётчиков и ремонтов</CardTitle>

        <div className="mb-3 flex flex-wrap items-center gap-2">
          {STATUS_FILTERS.map((filter) => (
            <button
              key={filter.key}
              type="button"
              aria-pressed={statusFilter === filter.key}
              onClick={() => setStatusFilter(filter.key)}
              className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                statusFilter === filter.key
                  ? 'bg-post-blue text-white'
                  : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
              }`}
            >
              {filter.label}
            </button>
          ))}
          <div className="ml-auto w-full sm:w-52">
            <OptionSelect
              aria-label="Вид работы"
              placeholder="Все виды работ"
              value={typeFilter}
              options={optionsFromMap(TASK_TYPE_LABELS)}
              onChange={(e) => setTypeFilter(e.target.value as '' | MaintenanceTaskType)}
              className="!py-1.5 text-xs"
            />
          </div>
        </div>

        <div className="space-y-2.5">
          {tasks.isLoading &&
            Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-16" />)}

          {visible.map((task) => (
            <div
              key={task.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3.5"
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-post-light px-2 py-0.5 text-xs font-semibold text-post-blue">
                    ОПС {task.postal_code}
                  </span>
                  <span className="font-semibold text-slate-900">{task.title}</span>
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {labelOf(TASK_TYPE_LABELS, task.task_type)} • План: {formatDate(task.scheduled_date)}
                  {task.completed_date && <> • Выполнено: {formatDate(task.completed_date)}</>} •
                  Подрядчик: {task.contractor_name ?? 'Собственная служба'}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <TaskStatusBadge
                  value={task.status !== 'done' && isOverdue(task, today) ? 'overdue' : task.status}
                />
                {task.status !== 'done' && (
                  <Button
                    variant="success"
                    size="sm"
                    disabled={!canComplete}
                    loading={updateTask.isPending && updateTask.variables?.taskId === task.id}
                    onClick={() => requestDone(task)}
                    icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                  >
                    Выполнено
                  </Button>
                )}
              </div>
            </div>
          ))}

          {!tasks.isLoading && !tasks.isError && visible.length === 0 && (
            <EmptyState title="По выбранным условиям работ нет" />
          )}
        </div>
      </Card>
    </div>
  );
}
