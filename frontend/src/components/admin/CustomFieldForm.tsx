import { useState, type FormEvent } from 'react';
import { Plus } from 'lucide-react';
import type { CustomFieldEntityType, CustomFieldValueType } from '../../api/types';
import { useCreateCustomField } from '../../hooks/queries';
import { errorMessage } from '../../lib/errors';
import { CUSTOM_FIELD_ENTITY_LABELS, CUSTOM_FIELD_TYPE_LABELS } from '../../lib/labels';
import { CODE_RE, slugify } from '../../lib/slug';
import { Button } from '../ui/Button';
import { CheckboxField, OptionSelect, optionsFromMap } from '../ui/Controls';
import { Field, Input } from '../ui/Field';
import { useToast } from '../ui/Toast';

/** Новый параметр для отделения, оборудования, работы или вида ресурса: текст, число, дата или «да/нет». */
export function CustomFieldForm() {
  const toast = useToast();
  const create = useCreateCustomField();
  const [entity, setEntity] = useState<CustomFieldEntityType>('post_office');
  const [label, setLabel] = useState('');
  const [key, setKey] = useState('');
  const [keyEdited, setKeyEdited] = useState(false);
  const [type, setType] = useState<CustomFieldValueType>('text');
  const [required, setRequired] = useState(false);
  const [showErrors, setShowErrors] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const effectiveKey = keyEdited ? key : slugify(label);
  const errors: Record<string, string> = {};
  if (label.trim().length < 2) errors.label = 'Введите название поля';
  if (!CODE_RE.test(effectiveKey)) errors.key = 'Латиница, цифры и «_», начинается с буквы';
  const err = (name: string) => (showErrors ? errors[name] : undefined);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    if (Object.keys(errors).length > 0) {
      setShowErrors(true);
      return;
    }
    create.mutate(
      {
        entity_type: entity,
        field_key: effectiveKey,
        field_label: label.trim(),
        field_type: type,
        is_required: required,
      },
      {
        onSuccess: () => {
          toast.success(
            `Поле «${label.trim()}» создано: оно уже доступно в формах («${CUSTOM_FIELD_ENTITY_LABELS[entity]}»)`,
          );
          setLabel('');
          setKey('');
          setKeyEdited(false);
          setRequired(false);
          setShowErrors(false);
        },
        onError: (e) => setSubmitError(errorMessage(e, 'Не удалось создать поле')),
      },
    );
  };

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-3 rounded-xl border border-slate-200 p-3.5">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        Добавить пользовательское поле
      </div>
      {submitError && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
          {submitError}
        </div>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field label="Где появится поле" required>
          <OptionSelect
            value={entity}
            options={optionsFromMap(CUSTOM_FIELD_ENTITY_LABELS)}
            onChange={(e) => setEntity(e.target.value as CustomFieldEntityType)}
          />
        </Field>
        <Field label="Тип значения" required>
          <OptionSelect
            value={type}
            options={optionsFromMap(CUSTOM_FIELD_TYPE_LABELS)}
            onChange={(e) => setType(e.target.value as CustomFieldValueType)}
          />
        </Field>
        <Field label="Название поля" required error={err('label')}>
          <Input
            value={label}
            placeholder="Год капремонта кровли"
            onChange={(e) => setLabel(e.target.value)}
          />
        </Field>
        <Field label="Системный код" required error={err('key')} hint="Заполняется автоматически латиницей">
          <Input
            value={effectiveKey}
            placeholder="god_kapremonta_krovli"
            onChange={(e) => {
              setKey(e.target.value);
              setKeyEdited(true);
            }}
          />
        </Field>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <CheckboxField
          label="Обязательное поле"
          checked={required}
          onChange={(e) => setRequired(e.target.checked)}
        />
        <Button type="submit" size="sm" loading={create.isPending} icon={<Plus className="h-4 w-4" />}>
          Создать поле
        </Button>
      </div>
    </form>
  );
}
