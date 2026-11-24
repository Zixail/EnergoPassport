import { useState, type FormEvent } from 'react';
import type { EquipmentCreate } from '../../api/types';
import { useAddEquipment } from '../../hooks/queries';
import { useDictionaryOptions } from '../../hooks/useDictionaryOptions';
import { errorMessage } from '../../lib/errors';
import { EQUIPMENT_CATEGORY_LABELS, EQUIPMENT_CONDITION_LABELS } from '../../lib/labels';
import { Button } from '../ui/Button';
import { OptionSelect, optionsFromMap } from '../ui/Controls';
import { Field, Input } from '../ui/Field';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';
import { CustomFieldsEditor } from './CustomFieldsEditor';

interface EquipmentFormModalProps {
  officeId: number;
  postalCode: string;
  onClose: () => void;
}

/** Добавление оборудования в техпаспорт: мощность и теплоотдача идут в расчёт теплопритоков. */
export function EquipmentFormModal({ officeId, postalCode, onClose }: EquipmentFormModalProps) {
  const toast = useToast();
  const addEquipment = useAddEquipment();
  const categories = useDictionaryOptions('equipment_category', EQUIPMENT_CATEGORY_LABELS);
  const conditions = optionsFromMap(EQUIPMENT_CONDITION_LABELS);

  const [category, setCategory] = useState('');
  const [name, setName] = useState('');
  const [quantity, setQuantity] = useState('1');
  const [power, setPower] = useState('');
  const [hours, setHours] = useState('10');
  const [heatRatio, setHeatRatio] = useState('0.85');
  const [condition, setCondition] = useState('ok');
  const [customFields, setCustomFields] = useState<Record<string, unknown>>({});
  const [showErrors, setShowErrors] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const errors: Record<string, string> = {};
  if (!category) errors.category = 'Выберите категорию';
  if (name.trim().length < 1) errors.name = 'Введите название';
  if (!(Number(quantity) >= 1)) errors.quantity = 'Минимум 1';
  if (power.trim() === '' || Number.isNaN(Number(power)) || Number(power) < 0) errors.power = 'Не меньше 0';
  if (Number(hours) < 0 || Number(hours) > 24 || hours.trim() === '') errors.hours = 'От 0 до 24';
  if (Number(heatRatio) < 0 || Number(heatRatio) > 1 || heatRatio.trim() === '') errors.heatRatio = 'От 0 до 1';
  const err = (key: string) => (showErrors ? errors[key] : undefined);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    if (Object.keys(errors).length > 0) {
      setShowErrors(true);
      return;
    }
    const payload: EquipmentCreate = {
      category,
      name: name.trim(),
      quantity: Number(quantity),
      power_kw: Number(power.replace(',', '.')),
      avg_hours_per_day: Number(hours.replace(',', '.')),
      heat_emission_ratio: Number(heatRatio.replace(',', '.')),
      condition_status: condition,
      custom_fields: customFields,
    };
    addEquipment.mutate(
      { officeId, payload },
      {
        onSuccess: () => {
          toast.success('Оборудование добавлено в паспорт');
          onClose();
        },
        onError: (e) => setSubmitError(errorMessage(e, 'Не удалось добавить оборудование')),
      },
    );
  };

  return (
    <Modal
      open
      onClose={onClose}
      title={`Оборудование ОПС ${postalCode}`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Отмена
          </Button>
          <Button type="submit" form="equipment-form" loading={addEquipment.isPending}>
            Добавить
          </Button>
        </>
      }
    >
      <form id="equipment-form" onSubmit={handleSubmit} className="space-y-4" noValidate>
        {submitError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
            {submitError}
          </div>
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Категория" required error={err('category')}>
            <OptionSelect
              placeholder="Выберите категорию"
              value={category}
              options={categories}
              onChange={(e) => setCategory(e.target.value)}
            />
          </Field>
          <Field label="Название / модель" required error={err('name')}>
            <Input value={name} placeholder="Тепловая завеса 6 кВт" onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Количество, шт." required error={err('quantity')}>
            <Input type="number" min={1} value={quantity} onChange={(e) => setQuantity(e.target.value)} />
          </Field>
          <Field label="Мощность единицы, кВт" required error={err('power')}>
            <Input type="number" step="any" min={0} value={power} onChange={(e) => setPower(e.target.value)} />
          </Field>
          <Field label="Работает, часов в сутки" error={err('hours')}>
            <Input type="number" step="any" min={0} max={24} value={hours} onChange={(e) => setHours(e.target.value)} />
          </Field>
          <Field
            label="Доля тепла в помещение"
            error={err('heatRatio')}
            hint="От 0 до 1; обычно 0,7–0,95. Влияет на расчёт теплопритоков."
          >
            <Input type="number" step="0.05" min={0} max={1} value={heatRatio} onChange={(e) => setHeatRatio(e.target.value)} />
          </Field>
          <Field label="Состояние">
            <OptionSelect value={condition} options={conditions} onChange={(e) => setCondition(e.target.value)} />
          </Field>
        </div>
        <CustomFieldsEditor entityType="equipment" value={customFields} onChange={setCustomFields} />
      </form>
    </Modal>
  );
}
