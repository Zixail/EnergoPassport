import { useState, type FormEvent } from 'react';
import type {
  OwnershipType,
  PostOfficeCreate,
  PostOfficeDetail,
  PostOfficeUpdate,
} from '../../api/types';
import { useCreateOffice, useRegions, useUpdateOffice } from '../../hooks/queries';
import { useDictionaryOptions } from '../../hooks/useDictionaryOptions';
import { errorMessage } from '../../lib/errors';
import {
  HEATING_SOURCE_LABELS,
  OFFICE_TYPE_LABELS,
  OWNERSHIP_LABELS,
  WALL_MATERIAL_LABELS,
  WINDOW_TYPE_LABELS,
} from '../../lib/labels';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { CheckboxField, OptionSelect, optionsFromMap } from '../ui/Controls';
import { Field, Input } from '../ui/Field';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';
import { CustomFieldsEditor } from './CustomFieldsEditor';

interface FormState {
  postal_code: string;
  name: string;
  region_id: string;
  office_type: string;
  ownership_type: string;
  tso_name: string;
  tso_contract_number: string;
  tso_temp_schedule: string;
  address: string;
  lat: string;
  lon: string;
  area_sqm: string;
  ceiling_height_m: string;
  floors_total: string;
  floor_num: string;
  wall_material: string;
  window_type: string;
  has_cold_extension: boolean;
  heating_source: string;
  has_weather_automation: boolean;
  work_hours_per_week: string;
  staff_count: string;
  monthly_visitors: string;
  responsible_name: string;
  responsible_phone: string;
}

type Errors = Partial<Record<keyof FormState, string>>;

const DEFAULTS: FormState = {
  postal_code: '',
  name: '',
  region_id: '',
  office_type: 'urban_standard',
  ownership_type: '',
  tso_name: '',
  tso_contract_number: '',
  tso_temp_schedule: '',
  address: '',
  lat: '',
  lon: '',
  area_sqm: '',
  ceiling_height_m: '3',
  floors_total: '1',
  floor_num: '1',
  wall_material: 'brick',
  window_type: 'pvc_single',
  has_cold_extension: false,
  heating_source: 'central_tso',
  has_weather_automation: false,
  work_hours_per_week: '60',
  staff_count: '5',
  monthly_visitors: '3500',
  responsible_name: '',
  responsible_phone: '',
};

function fromOffice(office: PostOfficeDetail): FormState {
  const text = (value: number | undefined | null, fallback: string) =>
    value === undefined || value === null ? fallback : String(value);
  return {
    postal_code: office.postal_code,
    name: office.name,
    region_id: String(office.region_id),
    office_type: office.office_type,
    ownership_type: office.ownership_type ?? '',
    tso_name: office.tso_name ?? '',
    tso_contract_number: office.tso_contract_number ?? '',
    tso_temp_schedule: office.tso_temp_schedule ?? '',
    address: office.address,
    lat: text(office.lat, ''),
    lon: text(office.lon, ''),
    area_sqm: String(office.area_sqm),
    ceiling_height_m: text(office.ceiling_height_m, DEFAULTS.ceiling_height_m),
    floors_total: text(office.floors_total, DEFAULTS.floors_total),
    floor_num: text(office.floor_num, DEFAULTS.floor_num),
    wall_material: office.wall_material ?? DEFAULTS.wall_material,
    window_type: office.window_type ?? DEFAULTS.window_type,
    has_cold_extension: office.has_cold_extension ?? false,
    heating_source: office.heating_source ?? DEFAULTS.heating_source,
    has_weather_automation: office.has_weather_automation ?? false,
    work_hours_per_week: text(office.work_hours_per_week, DEFAULTS.work_hours_per_week),
    staff_count: text(office.staff_count, DEFAULTS.staff_count),
    monthly_visitors: text(office.monthly_visitors, DEFAULTS.monthly_visitors),
    responsible_name: office.responsible_name ?? '',
    responsible_phone: office.responsible_phone ?? '',
  };
}

function optionalNumber(text: string): number | undefined {
  if (text.trim() === '') {
    return undefined;
  }
  const parsed = Number(text.replace(',', '.'));
  return Number.isNaN(parsed) ? undefined : parsed;
}

function toPayload(form: FormState): Omit<PostOfficeCreate, 'custom_fields'> {
  return {
    postal_code: form.postal_code.trim(),
    name: form.name.trim(),
    region_id: Number(form.region_id),
    office_type: form.office_type,
    ownership_type: (form.ownership_type || undefined) as OwnershipType | undefined,
    tso_name: form.tso_name.trim() || undefined,
    tso_contract_number: form.tso_contract_number.trim() || undefined,
    tso_temp_schedule: form.tso_temp_schedule.trim() || undefined,
    address: form.address.trim(),
    lat: optionalNumber(form.lat),
    lon: optionalNumber(form.lon),
    area_sqm: Number(form.area_sqm.replace(',', '.')),
    ceiling_height_m: Number(form.ceiling_height_m.replace(',', '.')),
    floors_total: Number(form.floors_total),
    floor_num: Number(form.floor_num),
    wall_material: form.wall_material,
    window_type: form.window_type,
    has_cold_extension: form.has_cold_extension,
    heating_source: form.heating_source,
    has_weather_automation: form.has_weather_automation,
    work_hours_per_week: Number(form.work_hours_per_week.replace(',', '.')),
    staff_count: Number(form.staff_count),
    monthly_visitors: Number(form.monthly_visitors),
    responsible_name: form.responsible_name.trim() || undefined,
    responsible_phone: form.responsible_phone.trim() || undefined,
  };
}

/** Поля, которые при очистке отправляются как `null`, чтобы сервер стёр значение. */
const CLEARABLE = new Set([
  'ownership_type',
  'tso_name',
  'tso_contract_number',
  'tso_temp_schedule',
  'lat',
  'lon',
  'responsible_name',
  'responsible_phone',
]);

/** Проверка тех же ограничений, что и на бэкенде (schemas.PostOfficeCreate). */
function validate(form: FormState, isEdit: boolean): Errors {
  const errors: Errors = {};
  const postal = form.postal_code.trim();
  if (!isEdit && (postal.length < 4 || postal.length > 12)) {
    errors.postal_code = 'От 4 до 12 символов (почтовый индекс)';
  }
  if (form.name.trim().length < 2) {
    errors.name = 'Введите название (минимум 2 символа)';
  }
  if (!form.region_id) {
    errors.region_id = 'Выберите регион';
  }
  if (form.address.trim().length < 3) {
    errors.address = 'Введите адрес';
  }
  const area = Number(form.area_sqm.replace(',', '.'));
  if (form.area_sqm.trim() === '' || Number.isNaN(area) || area <= 0) {
    errors.area_sqm = 'Площадь должна быть больше 0';
  }
  const ceiling = Number(form.ceiling_height_m.replace(',', '.'));
  if (Number.isNaN(ceiling) || ceiling <= 0) {
    errors.ceiling_height_m = 'Больше 0';
  }
  if (!(Number(form.floors_total) >= 1)) {
    errors.floors_total = 'Минимум 1';
  }
  if (!(Number(form.floor_num) >= 1)) {
    errors.floor_num = 'Минимум 1';
  }
  const hours = Number(form.work_hours_per_week.replace(',', '.'));
  if (Number.isNaN(hours) || hours < 0 || hours > 168) {
    errors.work_hours_per_week = 'От 0 до 168';
  }
  if (!(Number(form.staff_count) >= 0)) {
    errors.staff_count = 'Не меньше 0';
  }
  if (!(Number(form.monthly_visitors) >= 0)) {
    errors.monthly_visitors = 'Не меньше 0';
  }
  return errors;
}

interface OfficeFormModalProps {
  /** Если передано — режим редактирования паспорта, иначе — создание нового отделения. */
  office?: PostOfficeDetail;
  onClose: () => void;
  onSaved?: (office: PostOfficeDetail) => void;
}

export function OfficeFormModal({ office, onClose, onSaved }: OfficeFormModalProps) {
  const isEdit = office !== undefined;
  const toast = useToast();
  const regions = useRegions();
  const createOffice = useCreateOffice();
  const updateOffice = useUpdateOffice();

  const officeTypes = useDictionaryOptions('office_type', OFFICE_TYPE_LABELS);
  const wallMaterials = useDictionaryOptions('wall_material', WALL_MATERIAL_LABELS);
  const windowTypes = optionsFromMap(WINDOW_TYPE_LABELS);
  const heatingSources = optionsFromMap(HEATING_SOURCE_LABELS);
  const { inScope } = useRole();
  // Вошедший пользователь с привязкой к региону заводит отделения только в нём
  const regionOptions = (regions.data ?? [])
    .filter((r) => inScope({ id: office?.id ?? 0, region_id: r.id }))
    .map((r) => ({ value: String(r.id), label: r.name }));

  const [initial] = useState<FormState>(() => (office ? fromOffice(office) : DEFAULTS));
  const [initialCustom] = useState<Record<string, unknown>>(() => ({ ...(office?.custom_fields ?? {}) }));
  const [form, setForm] = useState<FormState>(initial);
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(initialCustom);
  const [showErrors, setShowErrors] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const errors = validate(form, isEdit);
  const pending = createOffice.isPending || updateOffice.isPending;

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));
  const err = (key: keyof FormState) => (showErrors ? errors[key] : undefined);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setSubmitError(null);
    if (Object.keys(errors).length > 0) {
      setShowErrors(true);
      return;
    }

    if (!isEdit) {
      createOffice.mutate(
        { ...toPayload(form), custom_fields: customFields },
        {
          onSuccess: (created) => {
            toast.success(`Отделение ${created.postal_code} создано`);
            onSaved?.(created);
            onClose();
          },
          onError: (e) => setSubmitError(errorMessage(e, 'Не удалось создать отделение')),
        },
      );
      return;
    }

    const next = toPayload(form);
    const base = toPayload(initial);
    const patch: PostOfficeUpdate = {};
    for (const key of Object.keys(next) as Array<keyof typeof next>) {
      if (key !== 'postal_code' && next[key] !== base[key]) {
        (patch as Record<string, unknown>)[key] =
          next[key] === undefined && CLEARABLE.has(key) ? null : next[key];
      }
    }
    if (JSON.stringify(customFields) !== JSON.stringify(initialCustom)) {
      patch.custom_fields = customFields;
    }
    if (Object.keys(patch).length === 0) {
      toast.info('Изменений нет');
      onClose();
      return;
    }
    updateOffice.mutate(
      { officeId: office.id, payload: patch },
      {
        onSuccess: (updated) => {
          toast.success('Паспорт отделения обновлён');
          onSaved?.(updated);
          onClose();
        },
        onError: (e) => setSubmitError(errorMessage(e, 'Не удалось сохранить изменения')),
      },
    );
  };

  return (
    <Modal
      open
      size="lg"
      onClose={onClose}
      title={isEdit ? `Паспорт ОПС ${office.postal_code}: редактирование` : 'Новое отделение'}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Отмена
          </Button>
          <Button type="submit" form="office-form" loading={pending}>
            {isEdit ? 'Сохранить изменения' : 'Создать отделение'}
          </Button>
        </>
      }
    >
      <form id="office-form" onSubmit={handleSubmit} className="space-y-5" noValidate>
        {submitError && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
            {submitError}
          </div>
        )}

        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Основное</h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <Field label="Название" required error={err('name')}>
                <Input
                  value={form.name}
                  placeholder="Например, ОПС № 101000 Центральное"
                  onChange={(e) => set('name', e.target.value)}
                />
              </Field>
            </div>
            <Field label="Почтовый индекс" required error={err('postal_code')} hint={isEdit ? 'Индекс зафиксирован в карточке' : undefined}>
              <Input
                value={form.postal_code}
                disabled={isEdit}
                placeholder="6 цифр индекса"
                onChange={(e) => set('postal_code', e.target.value)}
              />
            </Field>
            <Field label="Регион" required error={err('region_id')}>
              <OptionSelect
                placeholder="Выберите регион"
                value={form.region_id}
                options={regionOptions}
                onChange={(e) => set('region_id', e.target.value)}
              />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Тип отделения" required>
                <OptionSelect
                  value={form.office_type}
                  options={officeTypes}
                  onChange={(e) => set('office_type', e.target.value)}
                />
              </Field>
            </div>
            <div className="sm:col-span-2">
              <Field label="Адрес" required error={err('address')}>
                <Input
                  value={form.address}
                  placeholder="Населённый пункт, улица, дом"
                  onChange={(e) => set('address', e.target.value)}
                />
              </Field>
            </div>
            <Field label="Широта (необязательно)" hint="Десятичные градусы с. ш.">
              <Input type="number" step="any" placeholder="55,75" value={form.lat} onChange={(e) => set('lat', e.target.value)} />
            </Field>
            <Field label="Долгота (необязательно)" hint="Десятичные градусы в. д.">
              <Input type="number" step="any" placeholder="37,61" value={form.lon} onChange={(e) => set('lon', e.target.value)} />
            </Field>
          </div>
        </section>

        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Здание и теплоконтур
          </h3>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Field label="Площадь, м²" required error={err('area_sqm')}>
              <Input type="number" step="any" min={0} value={form.area_sqm} onChange={(e) => set('area_sqm', e.target.value)} />
            </Field>
            <Field label="Потолки, м" error={err('ceiling_height_m')}>
              <Input type="number" step="any" min={0} value={form.ceiling_height_m} onChange={(e) => set('ceiling_height_m', e.target.value)} />
            </Field>
            <Field label="Этажей в здании" error={err('floors_total')}>
              <Input type="number" min={1} value={form.floors_total} onChange={(e) => set('floors_total', e.target.value)} />
            </Field>
            <Field label="Этаж ОПС" error={err('floor_num')}>
              <Input type="number" min={1} value={form.floor_num} onChange={(e) => set('floor_num', e.target.value)} />
            </Field>
            <div className="col-span-2">
              <Field label="Материал стен">
                <OptionSelect value={form.wall_material} options={wallMaterials} onChange={(e) => set('wall_material', e.target.value)} />
              </Field>
            </div>
            <div className="col-span-2">
              <Field label="Окна">
                <OptionSelect value={form.window_type} options={windowTypes} onChange={(e) => set('window_type', e.target.value)} />
              </Field>
            </div>
            <div className="col-span-2">
              <Field label="Теплоснабжение">
                <OptionSelect value={form.heating_source} options={heatingSources} onChange={(e) => set('heating_source', e.target.value)} />
              </Field>
            </div>
            <div className="col-span-2 flex flex-col justify-end gap-2">
              <CheckboxField
                label="Есть холодная пристройка / тамбур"
                checked={form.has_cold_extension}
                onChange={(e) => set('has_cold_extension', e.target.checked)}
              />
              <CheckboxField
                label="Погодозависимая автоматика (ПЗА)"
                checked={form.has_weather_automation}
                onChange={(e) => set('has_weather_automation', e.target.checked)}
              />
            </div>
          </div>
        </section>

        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            Размещение и договор ТСО
          </h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Размещение">
              <OptionSelect
                placeholder="Не указано"
                value={form.ownership_type}
                options={optionsFromMap(OWNERSHIP_LABELS)}
                onChange={(e) => set('ownership_type', e.target.value)}
              />
            </Field>
            <Field label="Поставщик тепла (ТСО)" hint="Теплоснабжающая организация по договору">
              <Input maxLength={200} value={form.tso_name} onChange={(e) => set('tso_name', e.target.value)} />
            </Field>
            <Field label="Номер договора ТСО">
              <Input maxLength={64} value={form.tso_contract_number} onChange={(e) => set('tso_contract_number', e.target.value)} />
            </Field>
            <Field label="График подачи / обратки, °C" hint="Например 95/70">
              <Input maxLength={32} value={form.tso_temp_schedule} onChange={(e) => set('tso_temp_schedule', e.target.value)} />
            </Field>
          </div>
        </section>

        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Эксплуатация</h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Field label="Часов работы в неделю" error={err('work_hours_per_week')}>
              <Input type="number" step="any" min={0} max={168} value={form.work_hours_per_week} onChange={(e) => set('work_hours_per_week', e.target.value)} />
            </Field>
            <Field label="Сотрудников в смене" error={err('staff_count')}>
              <Input type="number" min={0} value={form.staff_count} onChange={(e) => set('staff_count', e.target.value)} />
            </Field>
            <Field label="Посетителей в месяц" error={err('monthly_visitors')}>
              <Input type="number" min={0} value={form.monthly_visitors} onChange={(e) => set('monthly_visitors', e.target.value)} />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Ответственный" hint="ФИО куратора объекта / руководителя ОПС">
                <Input value={form.responsible_name} onChange={(e) => set('responsible_name', e.target.value)} />
              </Field>
            </div>
            <Field label="Телефон ответственного">
              <Input value={form.responsible_phone} onChange={(e) => set('responsible_phone', e.target.value)} />
            </Field>
          </div>
        </section>

        <CustomFieldsEditor entityType="post_office" value={customFields} onChange={setCustomFields} />
      </form>
    </Modal>
  );
}
