import { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import type { MaintenanceTask } from '../../api/types';
import { monthTitle, toIsoDate, todayIso } from '../../lib/dates';
import { TASK_TYPE_LABELS, labelOf } from '../../lib/labels';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { isOverdue } from './RemindersPanel';

const WEEKDAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];

function chipTone(task: MaintenanceTask, today: string): string {
  if (task.status === 'done') return 'bg-emerald-100 text-emerald-800';
  if (isOverdue(task, today)) return 'bg-rose-100 text-rose-800';
  return 'bg-amber-100 text-amber-800';
}

/** Календарь месяца: цветные метки работ по плановым датам. */
export function MonthCalendar({ tasks }: { tasks: MaintenanceTask[] }) {
  const today = todayIso();
  const [cursor, setCursor] = useState(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });

  const tasksByDate = useMemo(() => {
    const map = new Map<string, MaintenanceTask[]>();
    for (const task of tasks) {
      const list = map.get(task.scheduled_date) ?? [];
      list.push(task);
      map.set(task.scheduled_date, list);
    }
    return map;
  }, [tasks]);

  const cells = useMemo(() => {
    const year = cursor.getFullYear();
    const month = cursor.getMonth();
    const offset = (new Date(year, month, 1).getDay() + 6) % 7; // неделя с понедельника
    const daysInMonth = new Date(year, month + 1, 0).getDate();
    const result: Array<Date | null> = Array.from({ length: offset }, () => null);
    for (let day = 1; day <= daysInMonth; day += 1) {
      result.push(new Date(year, month, day));
    }
    while (result.length % 7 !== 0) {
      result.push(null);
    }
    return result;
  }, [cursor]);

  const shift = (delta: number) =>
    setCursor((prev) => new Date(prev.getFullYear(), prev.getMonth() + delta, 1));

  return (
    <Card padding="sm">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-slate-900">{monthTitle(cursor)}</h2>
        <div className="flex items-center gap-1.5">
          <Button variant="secondary" size="sm" aria-label="Предыдущий месяц" onClick={() => shift(-1)}>
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              const now = new Date();
              setCursor(new Date(now.getFullYear(), now.getMonth(), 1));
            }}
          >
            Сегодня
          </Button>
          <Button variant="secondary" size="sm" aria-label="Следующий месяц" onClick={() => shift(1)}>
            <ChevronRight className="h-4 w-4" />
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-7 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 text-xs">
        {WEEKDAYS.map((day) => (
          <div key={day} className="bg-slate-50 px-1.5 py-1 text-center font-semibold text-slate-500">
            {day}
          </div>
        ))}
        {cells.map((date, index) => {
          if (!date) {
            return <div key={`empty-${index}`} className="min-h-[56px] bg-slate-50/60 sm:min-h-[84px]" />;
          }
          const iso = toIsoDate(date);
          const dayTasks = tasksByDate.get(iso) ?? [];
          const isToday = iso === today;
          return (
            <div key={iso} className="min-h-[56px] bg-white p-1 sm:min-h-[84px]">
              <div
                className={`mb-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-full px-1 text-[11px] font-semibold ${
                  isToday ? 'bg-post-blue text-white' : 'text-slate-500'
                }`}
              >
                {date.getDate()}
              </div>
              <div className="space-y-0.5">
                {dayTasks.slice(0, 2).map((task) => (
                  <div
                    key={task.id}
                    title={`ОПС ${task.postal_code}: ${task.title} (${labelOf(TASK_TYPE_LABELS, task.task_type)})`}
                    className={`truncate rounded px-1 py-0.5 text-[10px] font-medium leading-tight ${chipTone(task, today)}`}
                  >
                    <span className="hidden sm:inline">{task.postal_code} • </span>
                    {task.title}
                  </div>
                ))}
                {dayTasks.length > 2 && (
                  <div className="px-1 text-[10px] font-medium text-slate-500">ещё {dayTasks.length - 2}</div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-slate-500">
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-amber-400" /> запланировано
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-rose-400" /> просрочено
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-emerald-400" /> выполнено
        </span>
      </div>
    </Card>
  );
}
