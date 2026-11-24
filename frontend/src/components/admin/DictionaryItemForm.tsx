import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import { useCreateDictionaryItem } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { CODE_RE, slugify } from '../../lib/slug';
import { Button } from '../ui/Button';
import { OptionSelect } from '../ui/Controls';
import { Field, Input } from '../ui/Field';
import { useToast } from '../ui/Toast';

const GROUPS = [
  { value: 'resource_type', label: 'Вид ресурса (счётчики и тарифы)' },
  { value: 'office_type', label: 'Тип отделения' },
  { value: 'wall_material', label: 'Материал стен' },
  { value: 'equipment_category', label: 'Категория оборудования' },
];

/** Добавление нового значения справочника или вида ресурса — без программиста. */
export function DictionaryItemForm() {
  const toast = useToast();
  const create = useCreateDictionaryItem();
  const [group, setGroup] = useState('resource_type');
  const [label, setLabel] = useState('');
  const [code, setCode] = useState('');
  const [codeEdited, setCodeEdited] = useState(false);
  const [unit, setUnit] = useState('');
  const [showErrors, setShowErrors] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const effectiveCode = codeEdited ? code : slugify(label);
  const errors: Record<string, string> = {};
  if (label.trim().length < 2) errors.label = 'Введите название';
  if (!CODE_RE.test(effectiveCode)) errors.code = 'Латиница, цифры и «_», начинается с буквы';
  if (group === 'resource_type' && unit.trim() === '') errors.unit = 'Укажите единицу измерения';
  const err = (key: string) => (showErrors ? errors[key] : undefined);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    if (Object.keys(errors).length > 0) {
      setShowErrors(true);
      return;
    }
    create.mutate(
      {
        dict_group: group,
        code: effectiveCode,
        label: label.trim(),
        unit: group === 'resource_type' ? unit.trim() : undefined,
      },
      {
        onSuccess: () => {
          toast.success(`«${label.trim()}» добавлено в справочник`);
          setLabel('');
          setCode('');
          setCodeEdited(false);
          setUnit('');
          setShowErrors(false);
        },
        onError: (e) => setSubmitError(errorMessage(e, 'Не удалось добавить элемент')),
      },
    );
  };

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-3 rounded-xl border border-slate-200 p-3.5">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        Добавить значение справочника
      </div>
      {submitError && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
          {submitError}
        </div>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field label="Справочник" required>
          <OptionSelect value={group} options={GROUPS} onChange={(e) => setGroup(e.target.value)} />
        </Field>
        <Field label="Название" required error={err('label')}>
          <Input
            value={label}
            placeholder={group === 'resource_type' ? 'Сжатый воздух' : 'Например, «Модульное здание»'}
            onChange={(e) => setLabel(e.target.value)}
          />
        </Field>
        <Field label="Код" required error={err('code')} hint="Формируется из названия, можно изменить">
          <Input
            value={effectiveCode}
            onChange={(e) => {
              setCode(e.target.value);
              setCodeEdited(true);
            }}
          />
        </Field>
        {group === 'resource_type' && (
          <Field label="Единица измерения" required error={err('unit')}>
            <Input value={unit} placeholder="м³" onChange={(e) => setUnit(e.target.value)} />
          </Field>
        )}
      </div>
      <Button type="submit" size="sm" loading={create.isPending} icon={<Plus className="h-4 w-4" />}>
        Добавить
      </Button>
    </form>
  );
}
