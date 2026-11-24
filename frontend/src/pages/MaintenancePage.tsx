import { CheckCircle2 } from 'lucide-react';
import { PageHeader } from '../components/layout/PageHeader';
import { TaskStatusBadge } from '../components/ui/Badges';
import { Button } from '../components/ui/Button';
import { Card, CardTitle } from '../components/ui/Card';
import { EmptyState, ErrorState, Skeleton } from '../components/ui/States';
import { useToast } from '../components/ui/Toast';
import { useMaintenanceTasks, useUpdateTask } from '../hooks/queries';
import { errorMessage } from '../lib/errors';
import { formatDate } from '../lib/format';
import { TASK_TYPE_LABELS, labelOf } from '../lib/labels';
import { useRole } from '../lib/role';

export function MaintenancePage() {
  const { can } = useRole();
  const toast = useToast();
  const tasks = useMaintenanceTasks();
  const updateTask = useUpdateTask();
  const list = tasks.data ?? [];
  const canComplete = can('maintenance:update');

  const markDone = (taskId: number) => {
    updateTask.mutate(
      {
        taskId,
        payload: { status: 'done', completed_date: new Date().toISOString().slice(0, 10) },
      },
      {
        onSuccess: () => toast.success('Работа отмечена выполненной'),
        onError: (err) => toast.error(errorMessage(err, 'Не удалось обновить статус задачи')),
      },
    );
  };

  return (
    <div>
      <PageHeader onRefresh={() => void tasks.refetch()} refreshing={tasks.isFetching} />

      {tasks.isError && (
        <div className="mb-5">
          <ErrorState message={errorMessage(tasks.error)} onRetry={() => void tasks.refetch()} />
        </div>
      )}

      <Card>
        <CardTitle>План-график уборок, планового ТО, поверок счётчиков и ремонтов</CardTitle>
        <div className="mt-4 space-y-2.5">
          {tasks.isLoading &&
            Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-16" />)}

          {list.map((task) => (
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
                <TaskStatusBadge value={task.status} />
                {task.status !== 'done' && (
                  <Button
                    variant="success"
                    size="sm"
                    disabled={!canComplete}
                    loading={updateTask.isPending && updateTask.variables?.taskId === task.id}
                    onClick={() => markDone(task.id)}
                    icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                  >
                    Выполнено
                  </Button>
                )}
              </div>
            </div>
          ))}

          {!tasks.isLoading && !tasks.isError && list.length === 0 && (
            <EmptyState title="Записи журнала эксплуатации пока отсутствуют" />
          )}
        </div>
      </Card>
    </div>
  );
}
