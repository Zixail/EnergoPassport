import { AlarmClock, BellRing } from 'lucide-react';
import type { MaintenanceTask } from '../../api/types';
import { daysBetween, relativeDays, todayIso } from '../../lib/dates';
import { formatDate } from '../../lib/format';
import { TASK_TYPE_LABELS, labelOf } from '../../lib/labels';
import { Card } from '../ui/Card';

const UPCOMING_DAYS = 14;

export function isOverdue(task: MaintenanceTask, today: string): boolean {
  return task.status === 'overdue' || (task.status === 'planned' && task.scheduled_date < today);
}

function ReminderRow({ task, days }: { task: MaintenanceTask; days: number }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 py-1.5 text-xs">
      <span>
        <b className="text-post-navy">ОПС {task.postal_code}</b> • {task.title}{' '}
        <span className="text-slate-400">({labelOf(TASK_TYPE_LABELS, task.task_type)})</span>
      </span>
      <span className={days < 0 ? 'font-semibold text-rose-700' : 'font-semibold text-amber-700'}>
        {formatDate(task.scheduled_date)} • {relativeDays(days)}
      </span>
    </li>
  );
}

/** Напоминания: что просрочено и что наступит в ближайшие две недели. */
export function RemindersPanel({ tasks }: { tasks: MaintenanceTask[] }) {
  const today = todayIso();
  const open = tasks.filter((t) => t.status !== 'done');
  const overdue = open
    .filter((t) => isOverdue(t, today))
    .sort((a, b) => a.scheduled_date.localeCompare(b.scheduled_date));
  const upcoming = open
    .filter((t) => !isOverdue(t, today))
    .map((t) => ({ task: t, days: daysBetween(today, t.scheduled_date) }))
    .filter(({ days }) => days >= 0 && days <= UPCOMING_DAYS)
    .sort((a, b) => a.days - b.days);

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Card tone="red" padding="sm">
        <div className="flex items-center gap-2 text-sm font-semibold text-rose-800">
          <BellRing className="h-4 w-4" />
          Просрочено: {overdue.length}
        </div>
        <ul className="mt-2 max-h-52 divide-y divide-rose-100 overflow-y-auto">
          {overdue.map((task) => (
            <ReminderRow key={task.id} task={task} days={daysBetween(today, task.scheduled_date)} />
          ))}
        </ul>
        {overdue.length === 0 && <p className="mt-2 text-xs text-slate-500">Просроченных работ нет.</p>}
      </Card>

      <Card tone="amber" padding="sm">
        <div className="flex items-center gap-2 text-sm font-semibold text-amber-800">
          <AlarmClock className="h-4 w-4" />
          Ближайшие {UPCOMING_DAYS} дней: {upcoming.length}
        </div>
        <ul className="mt-2 max-h-52 divide-y divide-amber-100 overflow-y-auto">
          {upcoming.map(({ task, days }) => (
            <ReminderRow key={task.id} task={task} days={days} />
          ))}
        </ul>
        {upcoming.length === 0 && (
          <p className="mt-2 text-xs text-slate-500">В ближайшие две недели работ не запланировано.</p>
        )}
      </Card>
    </div>
  );
}
