import { useState, type FormEvent } from 'react';
import type { AnomalyRecommendation, AnomalyStatusCode, MaintenanceTaskType } from '../../api/types';
import { useUpdateAnomaly } from '../../hooks/queries';
import { toIsoDate } from '../../lib/dates';
import { errorMessage } from '../../lib/errors';
import { ANOMALY_CODE_LABELS, labelOf } from '../../lib/labels';
import { Button } from '../ui/Button';
import { CheckboxField } from '../ui/Controls';
import { Field, Input, Textarea } from '../ui/Field';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

const TITLES: Record<AnomalyStatusCode, string> = {
  open: 'Открыть аномалию',
  in_progress: 'Взять аномалию в работу',
  resolved: 'Отметить устранённой',
  false_positive: 'Отметить ложным срабатыванием',
};

function inAWeek(): string {
  const date = new Date();
  date.setDate(date.getDate() + 7);
  return toIsoDate(date);
}

/** Смена статуса аномалии; при взятии в работу можно сразу завести задачу в журнале. */
export function AnomalyStatusModal({
  item,
  target,
  suggestedTaskType,
  onClose,
}: {
  item: AnomalyRecommendation;
  target: AnomalyStatusCode;
  suggestedTaskType: MaintenanceTaskType;
  onClose: () => void;
}) {
  const toast = useToast();
  const update = useUpdateAnomaly();
  const startsWork = target === 'in_progress';
  const [comment, setComment] = useState('');
  const [withTask, setWithTask] = useState(startsWork);
  const [title, setTitle] = useState(
    `${labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}: ${item.recommended_action_ru}`.slice(0, 190),
  );
  const [date, setDate] = useState(inAWeek);
  const [contractor, setContractor] = useState('');
  const [submitError, setSubmitError] = useState<string | null>(null);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    const createTask = startsWork && withTask;
    if (createTask && (title.trim().length < 2 || !date)) {
      setSubmitError('Укажите название задачи и плановую дату');
      return;
    }
    update.mutate(
      {
        anomalyId: item.id,
        payload: {
          status: target,
          comment: comment.trim() || undefined,
          ...(createTask
            ? {
                create_maintenance_task: true,
                task_type: suggestedTaskType,
                task_title: title.trim(),
                scheduled_date: date,
                contractor_name: contractor.trim() || undefined,
              }
            : {}),
        },
      },
      {
        onSuccess: (result) => {
          toast.success(
            result.maintenance_task
              ? 'Статус изменён, задача добавлена в журнал'
              : 'Статус аномалии изменён',
          );
          onClose();
        },
        onError: (e) => setSubmitError(errorMessage(e, 'Не удалось изменить статус')),
      },
    );
  };

  return (
    <Modal
      open
      onClose={onClose}
      title={TITLES[target]}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Отмена
          </Button>
          <Button type="submit" form="anomaly-status-form" loading={update.isPending}>
            Подтвердить
          </Button>
        </>
      }
    >
      <form id="anomaly-status-form" onSubmit={handleSubmit} className="space-y-4" noValidate>
        <p className="text-sm text-slate-700">
          <b>ОПС {item.postal_code}</b>: {labelOf(ANOMALY_CODE_LABELS, item.anomaly_code)}
        </p>
        {submitError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
            {submitError}
          </div>
        )}
        {!startsWork && (
          <p className="rounded-lg bg-post-warm px-3 py-2 text-xs text-slate-700">
            Это итоговый статус: изменить его потом нельзя.
          </p>
        )}
        <Field label="Комментарий" hint="Что проверили или что планируете сделать">
          <Textarea rows={2} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} />
        </Field>
        {startsWork && (
          <>
            <CheckboxField
              label="Создать задачу в журнале работ"
              checked={withTask}
              onChange={(e) => setWithTask(e.target.checked)}
            />
            {withTask && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="sm:col-span-2">
                  <Field label="Что нужно сделать" required>
                    <Input maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
                  </Field>
                </div>
                <Field label="Плановая дата" required>
                  <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
                </Field>
                <Field label="Подрядчик" hint="Необязательно (по умолчанию — служба АХД)">
                  <Input maxLength={160} value={contractor} onChange={(e) => setContractor(e.target.value)} />
                </Field>
              </div>
            )}
          </>
        )}
      </form>
    </Modal>
  );
}
