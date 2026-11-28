import { useState, type FormEvent } from 'react';
import type { MaintenanceTaskCreate, MaintenanceTaskType } from '../../api/types';
import { useCreateTask, useOffices } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { ENERGY_TASK_TYPE_LABELS } from '../../lib/labels';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { OptionSelect, optionsFromMap } from '../ui/Controls';
import { Field, Input, Textarea } from '../ui/Field';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';
import { CustomFieldsEditor } from './CustomFieldsEditor';

interface TaskFormModalProps {
  onClose: () => void;
  /** Значения по умолчанию, например при создании задачи из аномалии. */
  defaults?: Partial<MaintenanceTaskCreate>;
}

function inDays(days: number): string {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return date.toISOString().slice(0, 10);
}

/** Планирование работы: ремонт, плановое ТО, поверка счётчика или уборка. */
export function TaskFormModal({ onClose, defaults }: TaskFormModalProps) {
  const toast = useToast();
  const offices = useOffices();
  const createTask = useCreateTask();
  const { inScope } = useRole();

  const [officeId, setOfficeId] = useState(defaults?.office_id ? String(defaults.office_id) : '');
  const [taskType, setTaskType] = useState<MaintenanceTaskType>(defaults?.task_type ?? 'maintenance');
  const [title, setTitle] = useState(defaults?.title ?? '');
  const [contractor, setContractor] = useState(defaults?.contractor_name ?? '');
  const [date, setDate] = useState(defaults?.scheduled_date ?? inDays(7));
  const [cost, setCost] = useState(defaults?.cost_rub ? String(defaults.cost_rub) : '');
  const [notes, setNotes] = useState(defaults?.notes ?? '');
  const [customFields, setCustomFields] = useState<Record<string, unknown>>({});
  const [showErrors, setShowErrors] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const errors: Record<string, string> = {};
  if (!officeId) errors.office = 'Выберите отделение';
  if (title.trim().length < 2) errors.title = 'Опишите работу (минимум 2 символа)';
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) errors.date = 'Укажите дату';
  if (cost.trim() !== '' && (Number.isNaN(Number(cost)) || Number(cost) < 0)) errors.cost = 'Не меньше 0';
  const err = (key: string) => (showErrors ? errors[key] : undefined);

  const officeOptions = (offices.data ?? []).filter(inScope).map((o) => ({
    value: String(o.id),
    label: `${o.postal_code} — ${o.name}`,
  }));

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    if (Object.keys(errors).length > 0) {
      setShowErrors(true);
      return;
    }
    createTask.mutate(
      {
        office_id: Number(officeId),
        task_type: taskType,
        title: title.trim(),
        contractor_name: contractor.trim() || undefined,
        scheduled_date: date,
        cost_rub: cost.trim() === '' ? undefined : Number(cost),
        notes: notes.trim() || undefined,
        linked_anomaly_id: defaults?.linked_anomaly_id,
        custom_fields: customFields,
      },
      {
        onSuccess: () => {
          toast.success('Работа добавлена в журнал');
          onClose();
        },
        onError: (e) => setSubmitError(errorMessage(e, 'Не удалось создать задачу')),
      },
    );
  };

  return (
    <Modal
      open
      onClose={onClose}
      title="Запланировать работу"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Отмена
          </Button>
          <Button type="submit" form="task-form" loading={createTask.isPending}>
            Запланировать
          </Button>
        </>
      }
    >
      <form id="task-form" onSubmit={handleSubmit} className="space-y-4" noValidate>
        {submitError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
            {submitError}
          </div>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Отделение" required error={err('office')}>
            <OptionSelect
              placeholder="Выберите отделение"
              value={officeId}
              options={officeOptions}
              onChange={(e) => setOfficeId(e.target.value)}
            />
          </Field>
          <Field label="Вид работы" required>
            <OptionSelect
              value={taskType}
              options={optionsFromMap(ENERGY_TASK_TYPE_LABELS)}
              onChange={(e) => setTaskType(e.target.value as MaintenanceTaskType)}
            />
          </Field>
          <div className="sm:col-span-2">
            <Field label="Что нужно сделать" required error={err('title')}>
              <Input
                value={title}
                placeholder="Поверка счётчика электроэнергии"
                onChange={(e) => setTitle(e.target.value)}
              />
            </Field>
          </div>
          <Field label="Плановая дата" required error={err('date')}>
            <Input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </Field>
          <Field label="Подрядчик" hint="Пусто — собственная служба">
            <Input value={contractor} onChange={(e) => setContractor(e.target.value)} />
          </Field>
          <Field label="Стоимость, ₽" error={err('cost')}>
            <Input type="number" min={0} step="any" value={cost} onChange={(e) => setCost(e.target.value)} />
          </Field>
          <div className="sm:col-span-2">
            <Field label="Комментарий">
              <Textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </Field>
          </div>
        </div>
        <CustomFieldsEditor entityType="maintenance_task" value={customFields} onChange={setCustomFields} />
      </form>
    </Modal>
  );
}
