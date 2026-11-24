import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Building2,
  CalendarClock,
  CheckCircle2,
  Database,
  Download,
  FileSpreadsheet,
  Gauge,
  LayoutDashboard,
  Loader2,
  Menu,
  RefreshCw,
  ScanLine,
  ShieldCheck,
  SlidersHorizontal,
  UserCheck,
  X,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  downloadReadingsExport,
  getAnomalies,
  getAuditLogs,
  getDemoRole,
  getDictionaries,
  getHealth,
  getMaintenanceTasks,
  getNetworkOverview,
  getOfficeBenchmark,
  getOfficeDetail,
  getOffices,
  getReadings,
  getRegions,
  importReadingsFile,
  recognizeMeterOcr,
  runWhatIfSimulation,
  setDemoRole,
  updateMaintenanceTask,
} from './api/client';
import {
  DEMO_ROLES,
  type AnomalyRecommendation,
  type AuditLogEntry,
  type DictionariesBundle,
  type EfficiencyClass,
  type HealthResponse,
  type MaintenanceTask,
  type MeterReading,
  type NetworkOverview,
  type OcrResult,
  type PostOfficeDetail,
  type PostOfficeSummary,
  type Region,
  type RoleCode,
  type TargetDepartment,
  type TwinBenchmarkResponse,
  type WhatIfMeasureCode,
  type WhatIfResponse,
} from './api/types';
import { AiAssistantDrawer } from './components/AiAssistantDrawer';

type SectionId =
  | 'overview'
  | 'registry'
  | 'readings'
  | 'anomalies'
  | 'maintenance'
  | 'dictionaries';

const NAV_SECTIONS: Array<{
  id: SectionId;
  title: string;
  subtitle: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  {
    id: 'overview',
    title: '1. Сводка сети и регионы',
    subtitle: 'КПЭ, затраты и алерты служб',
    icon: LayoutDashboard,
  },
  {
    id: 'registry',
    title: '2. Реестр и Цифровой паспорт ОПС',
    subtitle: 'Карточки зданий, техника, счётчики',
    icon: Building2,
  },
  {
    id: 'readings',
    title: '3. Показания и OCR квитанций',
    subtitle: 'Ручной ввод, Excel/CSV и фото',
    icon: Gauge,
  },
  {
    id: 'anomalies',
    title: '4. Аномалии и симулятор «Что если»',
    subtitle: 'Эффект в ₽ и масштаб 30 000 ОПС',
    icon: SlidersHorizontal,
  },
  {
    id: 'maintenance',
    title: '5. Календарь ТО, уборок и поверок',
    subtitle: 'Контроль подрядчиков и сроков',
    icon: CalendarClock,
  },
  {
    id: 'dictionaries',
    title: '6. Гибкие справочники и Аудит ИБ',
    subtitle: 'No-Code поля и журнал действий',
    icon: Database,
  },
];

const EFFICIENCY_BADGE_STYLES: Record<EfficiencyClass, string> = {
  A: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  B: 'bg-green-100 text-green-800 border-green-300',
  C: 'bg-amber-100 text-amber-800 border-amber-300',
  D: 'bg-red-100 text-red-800 border-red-300',
  E: 'bg-rose-100 text-rose-900 border-rose-300',
};

const DEPARTMENT_LABELS: Record<TargetDepartment, string> = {
  maintenance: 'Эксплуатация (АХД)',
  security: 'Безопасность (СБ/ИБ)',
  it: 'ИТ-служба',
  hr: 'HR и охрана труда',
};

const WHAT_IF_MEASURES: Array<{ code: WhatIfMeasureCode; label: string }> = [
  { code: 'led_upgrade', label: 'Переход на LED-освещение и датчики зон' },
  { code: 'weather_automation', label: 'Погодозависимая автоматика отопления (ИТП)' },
  { code: 'thermal_curtain', label: 'Тепловая завеса тамбура / входной группы' },
  { code: 'window_replacement', label: 'Замена ветхих оконных блоков на ПВХ' },
  { code: 'night_power_policy', label: 'Регламент ночного энергосбережения ИТ/АХД' },
];

function formatRub(value?: number): string {
  if (value === undefined || Number.isNaN(value)) {
    return '—';
  }
  return `${Math.round(value).toLocaleString('ru-RU')} ₽`;
}

export function App() {
  const [activeSection, setActiveSection] = useState<SectionId>('overview');
  const [role, setRole] = useState<RoleCode>(() => getDemoRole());
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [aiDrawerOpen, setAiDrawerOpen] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Данные стартовых экранов по контрактам OpenAPI
  const [overview, setOverview] = useState<NetworkOverview | null>(null);
  const [regions, setRegions] = useState<Region[]>([]);
  const [offices, setOffices] = useState<PostOfficeSummary[]>([]);
  const [officeSearch, setOfficeSearch] = useState('');
  const [selectedOffice, setSelectedOffice] = useState<PostOfficeDetail | null>(null);
  const [passportTab, setPassportTab] = useState<
    'building' | 'equipment' | 'meters' | 'twins' | 'maintenance' | 'custom'
  >('building');
  const [twinBenchmark, setTwinBenchmark] = useState<TwinBenchmarkResponse | null>(null);

  const [readings, setReadings] = useState<MeterReading[]>([]);
  const [ocrResult, setOcrResult] = useState<OcrResult | null>(null);
  const [importStatus, setImportStatus] = useState<string | null>(null);

  const [anomalies, setAnomalies] = useState<AnomalyRecommendation[]>([]);
  const [deptFilter, setDeptFilter] = useState<TargetDepartment | 'all'>('all');
  const [selectedMeasures, setSelectedMeasures] = useState<WhatIfMeasureCode[]>([
    'led_upgrade',
    'weather_automation',
  ]);
  const [scaleSize, setScaleSize] = useState<number | undefined>(30000);
  const [whatIfResult, setWhatIfResult] = useState<WhatIfResponse | null>(null);

  const [tasks, setTasks] = useState<MaintenanceTask[]>([]);
  const [dictionaries, setDictionaries] = useState<DictionariesBundle | null>(null);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [auditNotice, setAuditNotice] = useState<string | null>(null);

  const handleRoleChange = (nextRole: RoleCode) => {
    setDemoRole(nextRole);
    setRole(nextRole);
  };

  const loadSectionData = useCallback(async () => {
    setLoading(true);
    setError(null);

    // Фоновая проверка статуса стенда
    getHealth()
      .then(setHealth)
      .catch(() => setHealth(null));

    try {
      if (activeSection === 'overview') {
        const [overviewData, regionsData] = await Promise.all([
          getNetworkOverview(),
          getRegions(),
        ]);
        setOverview(overviewData);
        setRegions(regionsData);
      } else if (activeSection === 'registry') {
        const list = await getOffices({ search: officeSearch || undefined });
        setOffices(list);
        if (list.length > 0) {
          const targetId =
            selectedOffice && list.some((o) => o.id === selectedOffice.id)
              ? selectedOffice.id
              : list[0].id;
          const detail = await getOfficeDetail(targetId);
          setSelectedOffice(detail);
          getOfficeBenchmark(targetId)
            .then(setTwinBenchmark)
            .catch(() => setTwinBenchmark(null));
        } else {
          setSelectedOffice(null);
          setTwinBenchmark(null);
        }
      } else if (activeSection === 'readings') {
        const list = await getReadings();
        setReadings(list);
      } else if (activeSection === 'anomalies') {
        const list = await getAnomalies({
          target_department: deptFilter === 'all' ? undefined : deptFilter,
        });
        setAnomalies(list);
      } else if (activeSection === 'maintenance') {
        const list = await getMaintenanceTasks();
        setTasks(list);
      } else if (activeSection === 'dictionaries') {
        const dicts = await getDictionaries();
        setDictionaries(dicts);
        try {
          const logs = await getAuditLogs();
          setAuditLogs(logs);
          setAuditNotice(null);
        } catch (auditErr) {
          setAuditLogs([]);
          setAuditNotice(
            auditErr instanceof Error
              ? auditErr.message
              : 'Журнал аудита ИБ доступен ролям Администратор / СБ.',
          );
        }
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Не удалось загрузить данные с API (/api/v1).',
      );
    } finally {
      setLoading(false);
    }
  }, [activeSection, deptFilter, officeSearch, role]);

  useEffect(() => {
    void loadSectionData();
  }, [loadSectionData]);

  const handleSelectOffice = async (officeId: number) => {
    try {
      const detail = await getOfficeDetail(officeId);
      setSelectedOffice(detail);
      getOfficeBenchmark(officeId)
        .then(setTwinBenchmark)
        .catch(() => setTwinBenchmark(null));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка загрузки паспорта ОПС');
    }
  };

  const handleOcrUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      setLoading(true);
      const result = await recognizeMeterOcr(file);
      setOcrResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка OCR распознавания');
    } finally {
      setLoading(false);
      e.target.value = '';
    }
  };

  const handleExcelImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      setLoading(true);
      const res = await importReadingsFile(file);
      setImportStatus(
        `Импортировано строк: ${res.imported_rows}, пропущено: ${res.skipped_rows}`,
      );
      const updated = await getReadings();
      setReadings(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка импорта файла');
    } finally {
      setLoading(false);
      e.target.value = '';
    }
  };

  const handleRunWhatIf = async () => {
    if (selectedMeasures.length === 0) return;
    try {
      setLoading(true);
      const res = await runWhatIfSimulation({
        measure_codes: selectedMeasures,
        scale_to_network_size: scaleSize,
      });
      setWhatIfResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка расчёта сценария «Что если»');
    } finally {
      setLoading(false);
    }
  };

  const handleMarkTaskDone = async (taskId: number) => {
    try {
      await updateMaintenanceTask(taskId, {
        status: 'done',
        completed_date: new Date().toISOString().slice(0, 10),
      });
      const refreshed = await getMaintenanceTasks();
      setTasks(refreshed);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось обновить статус задачи');
    }
  };

  const activeRoleMeta = DEMO_ROLES.find((r) => r.code === role) ?? DEMO_ROLES[3];

  return (
    <div className="min-h-screen flex flex-col bg-post-surface text-slate-900">
      {/* Фирменная шапка Почты России (#0055A5) */}
      <header className="sticky top-0 z-30 bg-post-blue text-white shadow-md">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 lg:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen((v) => !v)}
              className="rounded-lg p-2 text-white hover:bg-white/15 lg:hidden"
              aria-label="Открыть навигацию"
            >
              {mobileMenuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>

            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white text-post-blue font-bold shadow-sm">
              ПЭ
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-bold tracking-tight sm:text-lg">
                  Почта.ЭнергоПаспорт
                </span>
                <span className="hidden rounded-full bg-white/15 px-2.5 py-0.5 text-[11px] font-medium text-blue-100 sm:inline-block">
                  261-ФЗ • ИСО 50001
                </span>
              </div>
              <p className="text-xs text-blue-100">
                Цифровое управление энергоэффективностью сети ОПС
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {/* Индикатор связи с API */}
            <div
              className="hidden items-center gap-1.5 rounded-lg bg-post-navy/60 px-2.5 py-1.5 text-xs text-blue-100 xl:flex"
              title="Статус соединения с FastAPI (/api/v1/health)"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  health?.status === 'ok' ? 'bg-emerald-400' : 'bg-amber-400'
                }`}
              />
              <span>
                {health?.status === 'ok'
                  ? `API: ${health.llm_provider}`
                  : 'API ожидание стенда'}
              </span>
            </div>

            {/* Переключатель 5 ролей (X-Demo-Role) */}
            <label className="flex items-center gap-2 rounded-lg bg-white/10 px-2.5 py-1.5 text-xs">
              <UserCheck className="h-4 w-4 text-blue-200 shrink-0" />
              <span className="hidden text-blue-100 md:inline">Роль:</span>
              <select
                value={role}
                onChange={(e) => handleRoleChange(e.target.value as RoleCode)}
                className="rounded bg-white px-2 py-1 text-xs font-semibold text-post-navy focus:outline-none"
              >
                {DEMO_ROLES.map((item) => (
                  <option key={item.code} value={item.code}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>

            {/* Выгрузка для 1С */}
            <button
              type="button"
              onClick={() =>
                void downloadReadingsExport({ format: 'csv' }).catch((err: unknown) =>
                  setError(err instanceof Error ? err.message : 'Ошибка экспорта CSV'),
                )
              }
              className="hidden items-center gap-1.5 rounded-lg border border-white/25 bg-white/10 px-3 py-2 text-xs font-medium text-white transition hover:bg-white/20 sm:inline-flex"
            >
              <Download className="h-4 w-4" />
              CSV / 1С
            </button>

            {/* Кнопка ИИ-помощника */}
            <button
              type="button"
              onClick={() => setAiDrawerOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-3.5 py-2 text-xs font-semibold text-slate-950 shadow-sm transition hover:bg-amber-300"
            >
              <Bot className="h-4 w-4" />
              ИИ-помощник
            </button>
          </div>
        </div>
      </header>

      {/* Основной каркас: боковая панель + рабочая область */}
      <div className="mx-auto flex w-full max-w-[1440px] flex-1">
        {/* Боковая навигация по 6 ключевым разделам трека */}
        <aside
          className={`${
            mobileMenuOpen ? 'block' : 'hidden'
          } fixed inset-y-0 left-0 top-[64px] z-20 w-72 border-r border-slate-200 bg-white p-4 shadow-lg lg:static lg:block lg:w-72 lg:shrink-0 lg:shadow-none`}
        >
          <div className="mb-4 rounded-xl bg-post-warm p-3 border border-amber-200/60">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-post-navy">
              Активный профиль (X-Demo-Role)
            </div>
            <div className="mt-0.5 text-sm font-semibold text-slate-900">
              {activeRoleMeta.label}
            </div>
            <p className="mt-1 text-xs text-slate-600">{activeRoleMeta.shortHint}</p>
          </div>

          <nav className="space-y-1.5" aria-label="Разделы системы">
            {NAV_SECTIONS.map((item) => {
              const Icon = item.icon;
              const isActive = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setActiveSection(item.id);
                    setMobileMenuOpen(false);
                  }}
                  className={`flex w-full items-start gap-3 rounded-xl px-3 py-2.5 text-left transition ${
                    isActive
                      ? 'bg-post-blue text-white shadow-sm'
                      : 'text-slate-700 hover:bg-post-light hover:text-post-navy'
                  }`}
                >
                  <Icon
                    className={`mt-0.5 h-5 w-5 shrink-0 ${
                      isActive ? 'text-white' : 'text-post-blue'
                    }`}
                  />
                  <div>
                    <div className="text-sm font-semibold leading-snug">{item.title}</div>
                    <div
                      className={`text-xs ${
                        isActive ? 'text-blue-100' : 'text-slate-500'
                      }`}
                    >
                      {item.subtitle}
                    </div>
                  </div>
                </button>
              );
            })}
          </nav>
        </aside>

        {/* Контентная зона выбранного раздела */}
        <main className="flex-1 min-w-0 p-4 sm:p-6">
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">
                {NAV_SECTIONS.find((s) => s.id === activeSection)?.title}
              </h1>
              <p className="text-sm text-slate-500">
                Данные синхронизируются с <code className="text-post-blue">/api/v1</code> с
                передачей заголовка <code className="text-post-blue">X-Demo-Role: {role}</code>
              </p>
            </div>
            <button
              type="button"
              onClick={() => void loadSectionData()}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-sm transition hover:border-post-blue hover:text-post-blue disabled:opacity-50"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
              Обновить данные
            </button>
          </div>

          {/* Состояние ошибки / ожидания запуска бэкенда */}
          {error && (
            <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
                <div>
                  <div className="font-semibold">Нет ответа от API или доступ ограничен</div>
                  <p className="text-xs text-amber-900 mt-0.5">{error}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void loadSectionData()}
                className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
              >
                Повторить запрос
              </button>
            </div>
          )}

          {loading && (
            <div className="mb-4 flex items-center gap-2 rounded-lg bg-post-light px-3.5 py-2 text-xs font-medium text-post-navy">
              <Loader2 className="h-4 w-4 animate-spin text-post-blue" />
              Загрузка актуальных данных раздела...
            </div>
          )}

          {/* РАЗДЕЛ 1: Сводка сети и регионы */}
          {activeSection === 'overview' && (
            <div className="space-y-6">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="text-xs font-medium text-slate-500">Отделений в контуре</div>
                  <div className="mt-1 text-2xl font-bold text-post-navy">
                    {overview?.offices_count ?? '—'}
                  </div>
                  <div className="mt-1 text-xs text-slate-500">
                    Затраты/мес: {formatRub(overview?.total_cost_month_rub)}
                  </div>
                </div>

                <div className="rounded-2xl border border-emerald-200 bg-emerald-50/60 p-4 shadow-sm">
                  <div className="text-xs font-medium text-emerald-800">
                    Потенциал экономии в год
                  </div>
                  <div className="mt-1 text-2xl font-bold text-emerald-700">
                    {formatRub(overview?.potential_saving_year_rub)}
                  </div>
                  <div className="mt-1 text-xs text-emerald-800">
                    Масштаб 30 000 ОПС: {formatRub(overview?.scaled_30k_saving_year_rub)}
                  </div>
                </div>

                <div className="rounded-2xl border border-rose-200 bg-rose-50/50 p-4 shadow-sm">
                  <div className="text-xs font-medium text-rose-800">Активные аномалии</div>
                  <div className="mt-1 text-2xl font-bold text-rose-700">
                    {overview?.active_anomalies_count ?? '—'}
                  </div>
                  <div className="mt-1 text-xs text-rose-700">
                    Требуют реакции АХД / СБ / ИТ / HR
                  </div>
                </div>

                <div className="rounded-2xl border border-amber-200 bg-post-warm p-4 shadow-sm">
                  <div className="text-xs font-medium text-slate-700">
                    Просроченные ТО и поверки
                  </div>
                  <div className="mt-1 text-2xl font-bold text-amber-700">
                    {overview?.overdue_tasks_count ?? '—'}
                  </div>
                  <div className="mt-1 text-xs text-slate-600">
                    Контроль приборов учёта и подрядчиков
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2">
                  <h2 className="text-base font-semibold text-slate-900">
                    Структура затрат сети по видам ресурсов (₽/мес)
                  </h2>
                  <div className="mt-4 h-64">
                    {overview?.cost_by_resource?.length ? (
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={overview.cost_by_resource}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                          <XAxis dataKey="resource_name" tick={{ fontSize: 12 }} />
                          <YAxis tick={{ fontSize: 12 }} />
                          <Tooltip
                            formatter={(val: number) => [formatRub(val), 'Затраты']}
                          />
                          <Bar dataKey="cost_rub" fill="#0055A5" radius={[6, 6, 0, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    ) : (
                      <div className="flex h-full items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-400">
                        Ожидание данных /api/v1/analytics/overview
                      </div>
                    )}
                  </div>
                </div>

                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h2 className="text-base font-semibold text-slate-900">
                    Срез инцидентов по 4 службам
                  </h2>
                  <div className="mt-4 space-y-3">
                    {(['maintenance', 'security', 'it', 'hr'] as TargetDepartment[]).map(
                      (dept) => (
                        <div
                          key={dept}
                          className="flex items-center justify-between rounded-xl bg-post-surface px-3.5 py-2.5 border border-slate-200/80"
                        >
                          <span className="text-sm font-medium text-slate-700">
                            {DEPARTMENT_LABELS[dept]}
                          </span>
                          <span className="rounded-full bg-post-light px-2.5 py-0.5 text-sm font-bold text-post-blue">
                            {overview?.alerts_by_department?.[dept] ?? 0}
                          </span>
                        </div>
                      ),
                    )}
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h2 className="text-base font-semibold text-slate-900">
                  Климатические регионы и отопительный сезон (ГСОП)
                </h2>
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-2 pr-4">Код</th>
                        <th className="py-2 pr-4">Филиал / Регион</th>
                        <th className="py-2 pr-4">Климатическая зона</th>
                        <th className="py-2 pr-4">Норма t° внутри</th>
                        <th className="py-2">Отопительный сезон (сут.)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {regions.map((reg) => (
                        <tr key={reg.id}>
                          <td className="py-2.5 pr-4 font-mono text-xs text-post-blue">
                            {reg.code}
                          </td>
                          <td className="py-2.5 pr-4 font-medium">{reg.name}</td>
                          <td className="py-2.5 pr-4 text-slate-600">{reg.climate_zone}</td>
                          <td className="py-2.5 pr-4">
                            {reg.base_indoor_temp_c ?? 20} °C
                          </td>
                          <td className="py-2.5 font-semibold">
                            {reg.heating_season_days} дн.
                          </td>
                        </tr>
                      ))}
                      {regions.length === 0 && (
                        <tr>
                          <td colSpan={5} className="py-6 text-center text-slate-400">
                            Список регионов пока пуст (запустите seed бэкенда)
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* РАЗДЕЛ 2: Реестр и Цифровой паспорт ОПС */}
          {activeSection === 'registry' && (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm xl:col-span-5">
                <div className="mb-3 flex items-center gap-2">
                  <input
                    type="text"
                    value={officeSearch}
                    onChange={(e) => setOfficeSearch(e.target.value)}
                    placeholder="Поиск по индексу ОПС или адресу..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-post-blue focus:outline-none"
                  />
                </div>
                <div className="space-y-2.5 max-h-[580px] overflow-y-auto pr-1">
                  {offices.map((office) => (
                    <button
                      key={office.id}
                      type="button"
                      onClick={() => void handleSelectOffice(office.id)}
                      className={`w-full rounded-xl border p-3.5 text-left transition ${
                        selectedOffice?.id === office.id
                          ? 'border-post-blue bg-post-light/60'
                          : 'border-slate-200 bg-white hover:border-blue-300'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-post-navy">
                          ОПС {office.postal_code} — {office.name}
                        </span>
                        <span
                          className={`rounded-md border px-2 py-0.5 text-xs font-bold ${
                            EFFICIENCY_BADGE_STYLES[office.efficiency_class]
                          }`}
                        >
                          Класс {office.efficiency_class}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-500">{office.address}</p>
                      <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-700">
                        <span>Площадь: {office.area_sqm} м²</span>
                        <span>{office.specific_kwh_per_sqm.toFixed(1)} кВт·ч/м²</span>
                        <span>{office.cost_per_visitor_rub.toFixed(1)} ₽/посет.</span>
                        <span className="font-semibold text-post-blue">
                          {formatRub(office.total_cost_month_rub)}/мес
                        </span>
                      </div>
                    </button>
                  ))}
                  {offices.length === 0 && (
                    <div className="py-8 text-center text-sm text-slate-400">
                      Карточки отделений не найдены
                    </div>
                  )}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm xl:col-span-7">
                {selectedOffice ? (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-4">
                      <div>
                        <span className="text-xs font-semibold uppercase tracking-wide text-post-blue">
                          Цифровой энергопаспорт объекта
                        </span>
                        <h2 className="text-lg font-bold text-slate-900">
                          ОПС {selectedOffice.postal_code} • {selectedOffice.name}
                        </h2>
                        <p className="text-xs text-slate-500">
                          {selectedOffice.region_name} • {selectedOffice.address}
                        </p>
                      </div>
                      <span
                        className={`rounded-lg border px-3 py-1 text-sm font-bold ${
                          EFFICIENCY_BADGE_STYLES[selectedOffice.efficiency_class]
                        }`}
                      >
                        Энергокласс {selectedOffice.efficiency_class}
                      </span>
                    </div>

                    {/* 6 вкладок Цифрового паспорта ОПС по frontend/AGENTS.md */}
                    <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-3">
                      {(
                        [
                          ['building', 'Здание и теплоконтур'],
                          ['equipment', 'Оборудование и теплоотдача'],
                          ['meters', 'Счётчики и показания'],
                          ['twins', 'Сравнение с «близнецами»'],
                          ['maintenance', 'Журнал ТО и уборок'],
                          ['custom', 'Кастомные поля'],
                        ] as const
                      ).map(([tabKey, tabLabel]) => (
                        <button
                          key={tabKey}
                          type="button"
                          onClick={() => setPassportTab(tabKey)}
                          className={`rounded-lg px-2.5 py-1.5 text-xs font-semibold transition ${
                            passportTab === tabKey
                              ? 'bg-post-blue text-white'
                              : 'bg-post-surface text-slate-600 hover:bg-post-light hover:text-post-navy'
                          }`}
                        >
                          {tabLabel}
                        </button>
                      ))}
                    </div>

                    {passportTab === 'building' && (
                      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                        <div className="rounded-xl bg-post-warm p-3">
                          <div className="text-[11px] text-slate-500">Стены и окна</div>
                          <div className="mt-0.5 text-sm font-semibold">
                            {selectedOffice.wall_material ?? '—'} •{' '}
                            {selectedOffice.window_type ?? '—'}
                          </div>
                        </div>
                        <div className="rounded-xl bg-post-warm p-3">
                          <div className="text-[11px] text-slate-500">Площадь / потолки</div>
                          <div className="mt-0.5 text-sm font-semibold">
                            {selectedOffice.area_sqm} м² • {selectedOffice.ceiling_height_m ?? 3} м
                          </div>
                        </div>
                        <div className="rounded-xl bg-post-warm p-3">
                          <div className="text-[11px] text-slate-500">Источник тепла</div>
                          <div className="mt-0.5 text-sm font-semibold">
                            {selectedOffice.heating_source ?? '—'}
                          </div>
                        </div>
                        <div className="rounded-xl bg-post-warm p-3">
                          <div className="text-[11px] text-slate-500">Погодоавтоматика</div>
                          <div className="mt-0.5 text-sm font-semibold">
                            {selectedOffice.has_weather_automation ? 'Установлена' : 'Нет'}
                          </div>
                        </div>
                        <div className="rounded-xl bg-post-warm p-3">
                          <div className="text-[11px] text-slate-500">Посетителей / мес</div>
                          <div className="mt-0.5 text-sm font-semibold">
                            {selectedOffice.monthly_visitors.toLocaleString('ru-RU')}
                          </div>
                        </div>
                        <div className="rounded-xl bg-post-warm p-3">
                          <div className="text-[11px] text-slate-500">Ответственный</div>
                          <div className="mt-0.5 text-sm font-semibold">
                            {selectedOffice.responsible_name ?? 'Не указан'}
                          </div>
                        </div>
                      </div>
                    )}

                    {passportTab === 'equipment' && (
                      <div className="rounded-xl border border-slate-200 p-3.5">
                        <div className="mb-2 flex items-center justify-between text-xs">
                          <span className="font-semibold uppercase text-slate-500">
                            Оборудование ({selectedOffice.equipment?.length ?? 0})
                          </span>
                          <span className="font-semibold text-post-blue">
                            Суммарная теплоотдача: {selectedOffice.internal_heat_gain_kw ?? 0} кВт
                          </span>
                        </div>
                        <ul className="divide-y divide-slate-100 text-xs">
                          {(selectedOffice.equipment ?? []).map((eq) => (
                            <li key={eq.id} className="flex justify-between py-2">
                              <span>
                                <b>{eq.name}</b> ({eq.category}) × {eq.quantity} шт.
                              </span>
                              <span className="font-mono text-slate-600">
                                {eq.power_kw} кВт • статус: {eq.condition_status ?? 'ok'}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {passportTab === 'meters' && (
                      <div className="rounded-xl border border-slate-200 p-3.5">
                        <h3 className="text-xs font-semibold uppercase text-slate-500">
                          Приборы учёта ({selectedOffice.meters?.length ?? 0})
                        </h3>
                        <ul className="mt-2 divide-y divide-slate-100 text-xs">
                          {(selectedOffice.meters ?? []).map((m) => (
                            <li key={m.id} className="flex justify-between py-2">
                              <span>
                                <b>{m.resource_name}</b> • № {m.serial_number}
                              </span>
                              <span className="text-slate-600">
                                поверка до: {m.next_verification_date}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {passportTab === 'twins' && (
                      <div className="rounded-xl border border-slate-200 p-3.5 text-xs">
                        {twinBenchmark ? (
                          <div className="space-y-2.5">
                            <div className="font-semibold text-post-navy">
                              Когорта: {twinBenchmark.cohort_description}
                            </div>
                            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                              {twinBenchmark.metrics_comparison.map((mc, idx) => (
                                <div key={idx} className="rounded-lg bg-post-surface p-2.5">
                                  <div className="font-semibold uppercase text-slate-600">
                                    {mc.resource_code}
                                  </div>
                                  <div className="mt-1">
                                    Факт: <b>{mc.actual_per_sqm}</b> vs медиана:{' '}
                                    <b>{mc.cohort_median_per_sqm}</b> ({mc.diff_pct}%)
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        ) : (
                          <div className="py-4 text-center text-slate-400">
                            Данные когортного сравнения /analytics/benchmark/{selectedOffice.id}
                          </div>
                        )}
                      </div>
                    )}

                    {passportTab === 'maintenance' && (
                      <div className="rounded-xl border border-slate-200 p-3.5 text-xs text-slate-600">
                        Для управления работами, уборками и поверками данного отделения перейдите в
                        раздел «5. Календарь ТО, уборок и поверок» (фильтр{' '}
                        <code>office_id={selectedOffice.id}</code>).
                      </div>
                    )}

                    {passportTab === 'custom' && (
                      <div className="rounded-xl border border-slate-200 p-3.5 text-xs">
                        <div className="font-semibold uppercase text-slate-500">
                          Пользовательские поля (JSONB / No-Code)
                        </div>
                        <pre className="mt-2 overflow-x-auto rounded-lg bg-slate-50 p-2.5 text-[11px] text-slate-700">
                          {JSON.stringify(selectedOffice.custom_fields ?? {}, null, 2)}
                        </pre>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="flex h-64 items-center justify-center text-sm text-slate-400">
                    Выберите отделение слева для просмотра Цифрового паспорта
                  </div>
                )}
              </div>
            </div>
          )}

          {/* РАЗДЕЛ 3: Показания и OCR квитанций */}
          {activeSection === 'readings' && (
            <div className="space-y-6">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex items-center gap-2.5">
                    <ScanLine className="h-5 w-5 text-post-blue" />
                    <h2 className="text-base font-semibold">
                      OCR-распознавание фото счётчика / квитанции ЖКХ
                    </h2>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    Эндпоинт <code>POST /api/v1/readings/ocr</code> — предпросмотр реквизитов до
                    сохранения
                  </p>
                  <label className="mt-3 inline-flex cursor-pointer items-center gap-2 rounded-lg bg-post-blue px-4 py-2 text-xs font-semibold text-white hover:bg-post-navy">
                    Загрузить фото / скан
                    <input
                      type="file"
                      accept="image/*,.pdf"
                      onChange={(e) => void handleOcrUpload(e)}
                      className="hidden"
                    />
                  </label>
                  {ocrResult && (
                    <div className="mt-3 rounded-xl bg-post-light p-3 text-xs text-post-navy">
                      <div>
                        Ресурс: <b>{ocrResult.resource_code}</b> • Показание:{' '}
                        <b>{ocrResult.reading_value}</b> (уверенность:{' '}
                        {Math.round(ocrResult.confidence * 100)}%)
                      </div>
                      {ocrResult.serial_number && (
                        <div>Серийный №: {ocrResult.serial_number}</div>
                      )}
                    </div>
                  )}
                </div>

                <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <div className="flex items-center gap-2.5">
                    <FileSpreadsheet className="h-5 w-5 text-emerald-700" />
                    <h2 className="text-base font-semibold">
                      Пакетный импорт реестра CSV / Excel (.xlsx)
                    </h2>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    Эндпоинт <code>POST /api/v1/readings/import</code> с авторасчётом тарифов
                  </p>
                  <label className="mt-3 inline-flex cursor-pointer items-center gap-2 rounded-lg border border-post-blue bg-white px-4 py-2 text-xs font-semibold text-post-blue hover:bg-post-light">
                    Выбрать CSV / XLSX
                    <input
                      type="file"
                      accept=".csv,.xlsx,.xls"
                      onChange={(e) => void handleExcelImport(e)}
                      className="hidden"
                    />
                  </label>
                  {importStatus && (
                    <div className="mt-3 rounded-xl bg-emerald-50 p-3 text-xs text-emerald-800">
                      {importStatus}
                    </div>
                  )}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h2 className="text-base font-semibold">Журнал показаний приборов учёта</h2>
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                      <tr>
                        <th className="py-2 pr-3">ОПС ID</th>
                        <th className="py-2 pr-3">Ресурс</th>
                        <th className="py-2 pr-3">Период</th>
                        <th className="py-2 pr-3">Показание</th>
                        <th className="py-2 pr-3">Расход</th>
                        <th className="py-2 pr-3">Стоимость</th>
                        <th className="py-2">Источник / Статус</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {readings.slice(0, 25).map((r) => (
                        <tr key={r.id}>
                          <td className="py-2 pr-3 font-mono text-xs">#{r.office_id}</td>
                          <td className="py-2 pr-3 font-medium">{r.resource_code}</td>
                          <td className="py-2 pr-3">{r.period}</td>
                          <td className="py-2 pr-3">{r.reading_value}</td>
                          <td className="py-2 pr-3">
                            {r.consumption} {r.unit ?? ''}
                          </td>
                          <td className="py-2 pr-3 font-semibold">{formatRub(r.cost_rub)}</td>
                          <td className="py-2 text-xs">
                            <span className="rounded bg-slate-100 px-2 py-0.5">{r.source}</span>
                            {r.anomaly_detected && (
                              <span className="ml-1.5 rounded bg-rose-100 px-2 py-0.5 font-semibold text-rose-700">
                                Аномалия
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                      {readings.length === 0 && (
                        <tr>
                          <td colSpan={7} className="py-6 text-center text-slate-400">
                            Показания пока отсутствуют
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* РАЗДЕЛ 4: Аномалии и симулятор «Что если» */}
          {activeSection === 'anomalies' && (
            <div className="space-y-6">
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-base font-semibold">
                      Калькулятор сценариев «Что если» (1 ОПС → Регион → 30 000 ОПС)
                    </h2>
                    <p className="text-xs text-slate-500">
                      Расчёт CAPEX, срока окупаемости и годовой экономии в рублях
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      value={scaleSize ?? 0}
                      onChange={(e) => {
                        const v = Number(e.target.value);
                        setScaleSize(v === 0 ? undefined : v);
                      }}
                      className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium"
                    >
                      <option value={0}>Текущая выборка стенда</option>
                      <option value={1000}>Макрорегион (1 000 ОПС)</option>
                      <option value={30000}>Вся сеть Почты России (30 000 ОПС)</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => void handleRunWhatIf()}
                      className="rounded-lg bg-post-blue px-4 py-2 text-xs font-semibold text-white hover:bg-post-navy"
                    >
                      Рассчитать эффект
                    </button>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap gap-2">
                  {WHAT_IF_MEASURES.map((m) => {
                    const checked = selectedMeasures.includes(m.code);
                    return (
                      <button
                        key={m.code}
                        type="button"
                        onClick={() =>
                          setSelectedMeasures((prev) =>
                            checked ? prev.filter((c) => c !== m.code) : [...prev, m.code],
                          )
                        }
                        className={`rounded-full border px-3 py-1.5 text-xs font-medium transition ${
                          checked
                            ? 'border-post-blue bg-post-blue text-white'
                            : 'border-slate-300 bg-slate-50 text-slate-700 hover:border-post-blue'
                        }`}
                      >
                        {m.label}
                      </button>
                    );
                  })}
                </div>

                {whatIfResult && (
                  <div className="mt-4 grid grid-cols-1 gap-3 rounded-xl bg-post-warm p-4 sm:grid-cols-4">
                    <div>
                      <div className="text-xs text-slate-500">CAPEX выборки</div>
                      <div className="text-base font-bold">
                        {formatRub(whatIfResult.total_capex_rub)}
                      </div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">Годовая экономия</div>
                      <div className="text-base font-bold text-emerald-700">
                        {formatRub(whatIfResult.annual_saving_rub)}
                      </div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">Окупаемость</div>
                      <div className="text-base font-bold">
                        {whatIfResult.payback_months.toFixed(1)} мес.
                      </div>
                    </div>
                    <div>
                      <div className="text-xs text-slate-500">
                        Экстраполяция ({whatIfResult.scaled_network_size ?? 'сеть'} ОПС)
                      </div>
                      <div className="text-base font-bold text-post-blue">
                        {formatRub(whatIfResult.scaled_annual_saving_rub)}/год
                      </div>
                    </div>
                  </div>
                )}
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-base font-semibold">
                    Реестр объяснимых аномалий и рекомендаций
                  </h2>
                  <div className="flex flex-wrap gap-1.5">
                    {(
                      ['all', 'maintenance', 'security', 'it', 'hr'] as Array<
                        TargetDepartment | 'all'
                      >
                    ).map((dep) => (
                      <button
                        key={dep}
                        type="button"
                        onClick={() => setDeptFilter(dep)}
                        className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                          deptFilter === dep
                            ? 'bg-post-blue text-white'
                            : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                        }`}
                      >
                        {dep === 'all' ? 'Все службы' : DEPARTMENT_LABELS[dep]}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="space-y-3">
                  {anomalies.map((item) => (
                    <div
                      key={item.id}
                      className="rounded-xl border border-slate-200 bg-post-surface p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="font-semibold text-post-navy">
                          ОПС {item.postal_code} ({item.office_name}) • +{item.overconsumption_pct}
                          % по ресурсу {item.resource_code}
                        </div>
                        <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-bold text-emerald-800">
                          Эффект: {formatRub(item.potential_saving_rub_year)} / год
                        </span>
                      </div>
                      <p className="mt-1.5 text-sm text-slate-700">{item.explanation_ru}</p>
                      <p className="mt-1 text-xs font-medium text-post-blue">
                        Рекомендация ({DEPARTMENT_LABELS[item.target_department]}):{' '}
                        {item.recommended_action_ru}
                      </p>
                    </div>
                  ))}
                  {anomalies.length === 0 && (
                    <div className="py-6 text-center text-sm text-slate-400">
                      Аномалии по выбранному фильтру не найдены
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* РАЗДЕЛ 5: Календарь ТО, уборок и поверок */}
          {activeSection === 'maintenance' && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <h2 className="text-base font-semibold">
                План-график уборок, планового ТО, поверок счётчиков и ремонтов
              </h2>
              <div className="mt-4 space-y-2.5">
                {tasks.map((task) => (
                  <div
                    key={task.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3.5"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="rounded bg-post-light px-2 py-0.5 text-xs font-semibold text-post-blue">
                          ОПС {task.postal_code}
                        </span>
                        <span className="font-semibold text-slate-900">{task.title}</span>
                      </div>
                      <div className="mt-1 text-xs text-slate-500">
                        Тип: {task.task_type} • План: {task.scheduled_date} • Подрядчик:{' '}
                        {task.contractor_name ?? 'Собственная служба'}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                          task.status === 'done'
                            ? 'bg-emerald-100 text-emerald-800'
                            : task.status === 'overdue'
                              ? 'bg-rose-100 text-rose-800'
                              : 'bg-amber-100 text-amber-800'
                        }`}
                      >
                        {task.status}
                      </span>
                      {task.status !== 'done' && (
                        <button
                          type="button"
                          onClick={() => void handleMarkTaskDone(task.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-emerald-600 px-2.5 py-1 text-xs font-semibold text-emerald-700 hover:bg-emerald-50"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Выполнено
                        </button>
                      )}
                    </div>
                  </div>
                ))}
                {tasks.length === 0 && (
                  <div className="py-8 text-center text-sm text-slate-400">
                    Записи журнала эксплуатации пока отсутствуют
                  </div>
                )}
              </div>
            </div>
          )}

          {/* РАЗДЕЛ 6: Гибкие справочники и Аудит ИБ */}
          {activeSection === 'dictionaries' && (
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h2 className="text-base font-semibold">
                  Конструктор справочников и No-Code полей (без программиста)
                </h2>
                <p className="mt-1 text-xs text-slate-500">
                  Виды ресурсов ({dictionaries?.resource_types.length ?? 0}), элементы справочников (
                  {dictionaries?.items.length ?? 0}) и кастомные атрибуты (
                  {dictionaries?.custom_fields.length ?? 0})
                </p>

                <div className="mt-4 space-y-2">
                  <div className="text-xs font-semibold uppercase text-slate-500">
                    Виды учитываемых ресурсов
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {(dictionaries?.resource_types ?? []).map((rt) => (
                      <span
                        key={rt.code}
                        className="rounded-lg border border-slate-200 bg-post-surface px-2.5 py-1 text-xs font-medium"
                      >
                        {rt.name} ({rt.unit})
                      </span>
                    ))}
                  </div>
                </div>

                <div className="mt-4 space-y-2">
                  <div className="text-xs font-semibold uppercase text-slate-500">
                    Пользовательские параметры сущностей (CustomFieldDef)
                  </div>
                  {(dictionaries?.custom_fields ?? []).map((cf) => (
                    <div
                      key={cf.id}
                      className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-xs"
                    >
                      <span>
                        <b>{cf.field_label}</b> (<code>{cf.field_key}</code>)
                      </span>
                      <span className="rounded bg-post-light px-2 py-0.5 text-post-blue">
                        {cf.entity_type} • {cf.field_type}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-5 w-5 text-post-blue" />
                  <h2 className="text-base font-semibold">Журнал аудита ИБ (/api/v1/audit-logs)</h2>
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  Неизменяемый след действий операторов, правок паспортов и справочников
                </p>

                {auditNotice && (
                  <div className="mt-3 rounded-xl border border-blue-200 bg-post-light p-3 text-xs text-post-navy">
                    {auditNotice} (Переключите роль в шапке на «Администратор» для просмотра
                    журнала ИБ).
                  </div>
                )}

                <div className="mt-3 space-y-2 max-h-96 overflow-y-auto">
                  {auditLogs.map((log) => (
                    <div
                      key={log.id}
                      className="rounded-lg border border-slate-200 bg-post-surface p-2.5 text-xs"
                    >
                      <div className="flex justify-between font-medium">
                        <span>
                          {log.action} → {log.entity_type}{' '}
                          {log.entity_id ? `#${log.entity_id}` : ''}
                        </span>
                        <span className="text-slate-500">{log.user_role}</span>
                      </div>
                      <div className="mt-0.5 text-[11px] text-slate-500">
                        {log.timestamp} • {log.username}
                      </div>
                    </div>
                  ))}
                  {!auditNotice && auditLogs.length === 0 && (
                    <div className="py-6 text-center text-xs text-slate-400">
                      Записей в аудит-логе пока нет
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </main>
      </div>

      {/* Выдвижная панель ИИ-помощника */}
      <AiAssistantDrawer
        isOpen={aiDrawerOpen}
        onClose={() => setAiDrawerOpen(false)}
        selectedOfficeId={selectedOffice?.id}
      />
    </div>
  );
}

export default App;
