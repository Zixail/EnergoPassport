import { Link } from 'react-router-dom';
import { useMaintenanceTasks } from '../../hooks/queries';
import { todayIso } from '../../lib/dates';
import { errorMessage } from '../../lib/errors';
import { cleanTaskTitle, formatDate } from '../../lib/format';
import { TASK_TYPE_LABELS, labelOf } from '../../lib/labels';
import { CompleteTaskButton } from '../maintenance/CompleteTaskButton';
import { isOverdue } from '../maintenance/RemindersPanel';
import { TaskStatusBadge } from '../ui/Badges';
import { ErrorState, Skeleton } from '../ui/States';

/** Ремонты, ТО и поверки одного отделения плоским списком без внешней рамки. */
export function OfficeTasks({ officeId }: { officeId: number }) {
  const tasks = useMaintenanceTasks({ office_id: officeId });
  const today = todayIso();
  const rows = (tasks.data ?? [])
    .filter((t) => t.task_type !== 'cleaning')
    .sort(
      (a, b) =>
        Number(a.status === 'done') - Number(b.status === 'done') ||
        a.scheduled_date.localeCompare(b.scheduled_date),
    );

  return (
    <div className="text-xs">
      {tasks.isLoading && <Skeleton className="h-24" />}
      {tasks.isError && <ErrorState message={errorMessage(tasks.error)} />}
      <ul className="divide-y divide-post-border">
        {rows.map((task) => (
          <li key={task.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
            <span className="min-w-0">
              <b className="text-post-black">{cleanTaskTitle(task.title, task.postal_code)}</b>
              <span className="block text-post-metal">
                {labelOf(TASK_TYPE_LABELS, task.task_type)} · план {formatDate(task.scheduled_date)}
              </span>
            </span>
            <span className="flex items-center gap-2">
              <TaskStatusBadge
                value={task.status !== 'done' && isOverdue(task, today) ? 'overdue' : task.status}
              />
              {task.status !== 'done' && <CompleteTaskButton task={task} />}
            </span>
          </li>
        ))}
      </ul>
      {tasks.isSuccess && rows.length === 0 && (
        <p className="py-3 text-center text-post-metal">Ремонтов и поверок по отделению нет</p>
      )}
      <Link to="/maintenance" className="mt-3 inline-block font-semibold text-post-navy hover:underline">
        Все работы и поверки →
      </Link>
    </div>
  );
}
