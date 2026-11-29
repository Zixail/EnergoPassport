import type {
  AiChatRequest,
  AiChatResponse,
  AnomaliesFilterParams,
  AnomalyLifecycleResponse,
  AnomalyRecommendation,
  AnomalyStatusUpdate,
  AuditLogEntry,
  AuthRolesResponse,
  CustomFieldDef,
  CustomFieldDefCreate,
  DemoResetRequest,
  DemoResetResponse,
  DictionariesBundle,
  DictionaryItemCreate,
  Equipment,
  EquipmentCreate,
  ExportReadingsParams,
  HealthResponse,
  MaintenanceFilterParams,
  MaintenanceTask,
  MaintenanceTaskCreate,
  MaintenanceTaskUpdate,
  MeterReading,
  MeterReadingCreate,
  MlDiagnosticsOffice,
  MlDiagnosticsSummary,
  NetworkOverview,
  OcrResult,
  OfficesFilterParams,
  OverviewFilterParams,
  PeriodComparisonParams,
  PeriodComparisonResponse,
  PostOfficeCreate,
  PostOfficeDetail,
  PostOfficeSummary,
  PostOfficeUpdate,
  ReadingsFilterParams,
  ReadingsImportResult,
  Region,
  RoleCode,
  Tariff,
  TariffCreate,
  TariffUpdate,
  TwinBenchmarkResponse,
  VerificationCheckResult,
  WhatIfRequest,
  WhatIfResponse,
  TokenResponse,
  UserProfile,
} from './types';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';
const ROLE_STORAGE_KEY = 'energopassport_demo_role';

const VALID_ROLES: RoleCode[] = [
  'office_staff',
  'office_manager',
  'maintenance_service',
  'regional_manager',
  'admin',
];

function readInitialRole(): RoleCode {
  if (typeof window === 'undefined') {
    return 'regional_manager';
  }
  const saved = window.localStorage.getItem(ROLE_STORAGE_KEY) as RoleCode | null;
  if (saved && VALID_ROLES.includes(saved)) {
    return saved;
  }
  return 'regional_manager';
}

let activeDemoRole: RoleCode = readInitialRole();

export function getDemoRole(): RoleCode {
  return activeDemoRole;
}

export function setDemoRole(role: RoleCode): void {
  activeDemoRole = role;
  if (typeof window !== 'undefined') {
    window.localStorage.setItem(ROLE_STORAGE_KEY, role);
  }
}

/* ---------- JWT: токен живёт только в рамках вкладки браузера ---------- */

const TOKEN_STORAGE_KEY = 'energopassport_token';
export const AUTH_EXPIRED_EVENT = 'energopassport:auth-expired';

export function getAuthToken(): string | null {
  try {
    return window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) {
      window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // хранилище недоступно — вход действует до перезагрузки страницы
  }
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly details?: unknown;

  constructor(status: number, message: string, details?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.details = details;
  }
}

function buildQueryString(params?: object): string {
  if (!params) {
    return '';
  }
  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(params as Record<string, unknown>)) {
    if (value !== undefined && value !== null && value !== '') {
      searchParams.set(key, String(value));
    }
  }
  const serialized = searchParams.toString();
  return serialized ? `?${serialized}` : '';
}

interface RequestConfig extends Omit<RequestInit, 'body'> {
  body?: unknown;
  query?: object;
  roleOverride?: RoleCode;
}

async function request<T>(path: string, config: RequestConfig = {}): Promise<T> {
  const { body, query, roleOverride, headers: customHeaders, ...rest } = config;
  const url = `${API_BASE_URL}${path}${buildQueryString(query)}`;

  const headers = new Headers(customHeaders);
  headers.set('X-Demo-Role', roleOverride ?? activeDemoRole);
  // При входе по паролю роль берётся из токена, демо-заголовок сервер игнорирует
  const token = path === '/auth/login' ? null : getAuthToken();
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  let serializedBody: BodyInit | undefined;
  if (body instanceof FormData) {
    serializedBody = body;
  } else if (body !== undefined) {
    headers.set('Content-Type', 'application/json');
    serializedBody = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...rest,
      headers,
      body: serializedBody,
    });
  } catch (networkErr) {
    throw new ApiError(
      0,
      'Сервер API недоступен. Убедитесь, что бэкенд запущен на порту 8000 (или через docker compose).',
      networkErr,
    );
  }

  if (!response.ok) {
    let errorMessage = `Ошибка API (${response.status})`;
    let errorPayload: unknown;
    try {
      errorPayload = await response.json();
      if (
        errorPayload &&
        typeof errorPayload === 'object' &&
        'detail' in errorPayload &&
        typeof (errorPayload as { detail: unknown }).detail === 'string'
      ) {
        errorMessage = (errorPayload as { detail: string }).detail;
      }
    } catch {
      // тело ошибки не в формате JSON
    }
    if (response.status === 401 && token) {
      setAuthToken(null);
      window.dispatchEvent(new CustomEvent(AUTH_EXPIRED_EVENT));
    }
    throw new ApiError(response.status, errorMessage, errorPayload);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

/* ================= System & Auth ================= */

export function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health');
}

export function resetDemoStand(payload?: DemoResetRequest): Promise<DemoResetResponse> {
  return request<DemoResetResponse>('/system/demo-reset', {
    method: 'POST',
    body: payload ?? {},
    roleOverride: 'admin',
  });
}

export function getAuthRoles(): Promise<AuthRolesResponse> {
  return request<AuthRolesResponse>('/auth/roles');
}

export function login(username: string, password: string): Promise<TokenResponse> {
  return request<TokenResponse>('/auth/login', { method: 'POST', body: { username, password } });
}

export function getCurrentUser(): Promise<UserProfile> {
  return request<UserProfile>('/auth/me');
}

/* ================= Registry & Digital Passport ================= */

export function getRegions(): Promise<Region[]> {
  return request<Region[]>('/regions');
}

export function getOffices(filters?: OfficesFilterParams): Promise<PostOfficeSummary[]> {
  return request<PostOfficeSummary[]>('/offices', { query: filters });
}

export function createOffice(payload: PostOfficeCreate): Promise<PostOfficeDetail> {
  return request<PostOfficeDetail>('/offices', {
    method: 'POST',
    body: payload,
  });
}

export function getOfficeDetail(officeId: number): Promise<PostOfficeDetail> {
  return request<PostOfficeDetail>(`/offices/${officeId}`);
}

export function updateOffice(
  officeId: number,
  payload: PostOfficeUpdate,
): Promise<PostOfficeDetail> {
  return request<PostOfficeDetail>(`/offices/${officeId}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function addOfficeEquipment(
  officeId: number,
  payload: EquipmentCreate,
): Promise<Equipment> {
  return request<Equipment>(`/offices/${officeId}/equipment`, {
    method: 'POST',
    body: payload,
  });
}

/* ================= Meters, Readings, Import & OCR ================= */

export function getReadings(filters?: ReadingsFilterParams): Promise<MeterReading[]> {
  return request<MeterReading[]>('/readings', { query: filters });
}

export function createReading(payload: MeterReadingCreate): Promise<MeterReading> {
  return request<MeterReading>('/readings', {
    method: 'POST',
    body: payload,
  });
}

export function importReadingsFile(file: File): Promise<ReadingsImportResult> {
  const formData = new FormData();
  formData.append('file', file);
  return request<ReadingsImportResult>('/readings/import', {
    method: 'POST',
    body: formData,
  });
}

export function recognizeMeterOcr(file: File): Promise<OcrResult> {
  const formData = new FormData();
  formData.append('file', file);
  return request<OcrResult>('/readings/ocr', {
    method: 'POST',
    body: formData,
  });
}

/** Скачивает файл с API с теми же заголовками роли и входа, что и обычные запросы. */
async function downloadFile(path: string, query: object | undefined, fileName: string): Promise<void> {
  const token = getAuthToken();
  const response = await fetch(`${API_BASE_URL}${path}${buildQueryString(query)}`, {
    headers: {
      'X-Demo-Role': activeDemoRole,
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });

  if (!response.ok) {
    let message = `Не удалось скачать файл (${response.status})`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === 'string') {
        message = payload.detail;
      }
    } catch {
      // тело ошибки не в формате JSON
    }
    throw new ApiError(response.status, message);
  }

  const objectUrl = window.URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(objectUrl);
}

export function downloadReadingsExport(params?: ExportReadingsParams): Promise<void> {
  const format = params?.format ?? 'csv';
  const fileName =
    format === 'xml'
      ? 'energopassport_1c_enterprisedata.xml'
      : `energopassport_readings.${format}`;
  return downloadFile('/export/readings', { ...params, format }, fileName);
}

export function downloadImportTemplate(format: 'xlsx' | 'csv'): Promise<void> {
  return downloadFile('/readings/import/template', { format }, `shablon_pokazaniy.${format}`);
}

export function downloadAnomalyAct(anomalyId: number, format: 'html' | 'xlsx'): Promise<void> {
  return downloadFile(`/analytics/anomalies/${anomalyId}/act`, { format }, `akt_${anomalyId}.${format}`);
}

export async function fetchAnomalyActHtml(anomalyId: number): Promise<string> {
  const token = getAuthToken();
  const response = await fetch(
    `${API_BASE_URL}/analytics/anomalies/${anomalyId}/act${buildQueryString({ format: 'html' })}`,
    {
      headers: {
        'X-Demo-Role': activeDemoRole,
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    },
  );
  if (!response.ok) {
    let message = `Не удалось сформировать Акт (${response.status})`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === 'string') {
        message = payload.detail;
      }
    } catch {
      // тело ошибки не в формате JSON
    }
    throw new ApiError(response.status, message);
  }
  return response.text();
}

/** Открывает печатную форму Акта в новой вкладке браузера вместо принудительного скачивания файла. */
export async function openAnomalyActPrintView(anomalyId: number): Promise<void> {
  const previewWin = window.open('', '_blank');
  const token = getAuthToken();
  let response: Response;
  try {
    response = await fetch(
      `${API_BASE_URL}/analytics/anomalies/${anomalyId}/act${buildQueryString({ format: 'html' })}`,
      {
        headers: {
          'X-Demo-Role': activeDemoRole,
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
      },
    );
  } catch (err) {
    previewWin?.close();
    throw err;
  }

  if (!response.ok) {
    previewWin?.close();
    let message = `Не удалось сформировать Акт (${response.status})`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === 'string') {
        message = payload.detail;
      }
    } catch {
      // тело ошибки не в формате JSON
    }
    throw new ApiError(response.status, message);
  }

  const htmlText = await response.text();
  if (previewWin && !previewWin.closed) {
    previewWin.document.open();
    previewWin.document.write(htmlText);
    previewWin.document.close();
    return;
  }

  const blobUrl = window.URL.createObjectURL(new Blob([htmlText], { type: 'text/html;charset=utf-8' }));
  window.open(blobUrl, '_blank', 'noopener');
  window.setTimeout(() => window.URL.revokeObjectURL(blobUrl), 60_000);
}

/* ================= Analytics, Twin Benchmark & What-If ================= */

export function getNetworkOverview(params?: OverviewFilterParams): Promise<NetworkOverview> {
  return request<NetworkOverview>('/analytics/overview', { query: params });
}

export function getOfficeBenchmark(officeId: number): Promise<TwinBenchmarkResponse> {
  return request<TwinBenchmarkResponse>(`/analytics/benchmark/${officeId}`);
}

export function getAnomalies(filters?: AnomaliesFilterParams): Promise<AnomalyRecommendation[]> {
  return request<AnomalyRecommendation[]>('/analytics/anomalies', { query: filters });
}

export function updateAnomalyStatus(
  anomalyId: number,
  payload: AnomalyStatusUpdate,
): Promise<AnomalyLifecycleResponse> {
  return request<AnomalyLifecycleResponse>(`/analytics/anomalies/${anomalyId}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function getPeriodComparison(params: PeriodComparisonParams): Promise<PeriodComparisonResponse> {
  return request<PeriodComparisonResponse>('/analytics/period-comparison', { query: params });
}

export function runWhatIfSimulation(payload: WhatIfRequest): Promise<WhatIfResponse> {
  return request<WhatIfResponse>('/analytics/what-if', {
    method: 'POST',
    body: payload,
  });
}

export function getMlDiagnosticsSummary(): Promise<MlDiagnosticsSummary> {
  return request<MlDiagnosticsSummary>('/analytics/ml-diagnostics');
}

export function getMlDiagnosticsOffice(officeId: number): Promise<MlDiagnosticsOffice> {
  return request<MlDiagnosticsOffice>('/analytics/ml-diagnostics', { query: { office_id: officeId } });
}

/* ================= Maintenance Calendar & Logs ================= */

export function getMaintenanceTasks(
  filters?: MaintenanceFilterParams,
): Promise<MaintenanceTask[]> {
  return request<MaintenanceTask[]>('/maintenance', { query: filters });
}

export function createMaintenanceTask(payload: MaintenanceTaskCreate): Promise<MaintenanceTask> {
  return request<MaintenanceTask>('/maintenance', {
    method: 'POST',
    body: payload,
  });
}

export function updateMaintenanceTask(
  taskId: number,
  payload: MaintenanceTaskUpdate,
): Promise<MaintenanceTask> {
  return request<MaintenanceTask>(`/maintenance/${taskId}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function checkVerifications(daysAhead: number): Promise<VerificationCheckResult> {
  return request<VerificationCheckResult>('/maintenance/check-verifications', {
    method: 'POST',
    query: { days_ahead: daysAhead },
  });
}

/* ================= Regional Tariffs ================= */

export function getTariffs(): Promise<Tariff[]> {
  return request<Tariff[]>('/tariffs');
}

export function createTariff(payload: TariffCreate): Promise<Tariff> {
  return request<Tariff>('/tariffs', { method: 'POST', body: payload });
}

export function updateTariff(tariffId: number, payload: TariffUpdate): Promise<Tariff> {
  return request<Tariff>(`/tariffs/${tariffId}`, { method: 'PATCH', body: payload });
}

/* ================= No-Code Dictionaries & Custom Fields ================= */

export function getDictionaries(): Promise<DictionariesBundle> {
  return request<DictionariesBundle>('/dictionaries');
}

export function createDictionaryItem(payload: DictionaryItemCreate): Promise<unknown> {
  return request<unknown>('/dictionaries', {
    method: 'POST',
    body: payload,
  });
}

export function createCustomField(payload: CustomFieldDefCreate): Promise<CustomFieldDef> {
  return request<CustomFieldDef>('/custom-fields', {
    method: 'POST',
    body: payload,
  });
}

/* ================= AI Assistant & IB Audit Logs ================= */

export function sendAiChatMessage(payload: AiChatRequest): Promise<AiChatResponse> {
  return request<AiChatResponse>('/ai/chat', {
    method: 'POST',
    body: payload,
  });
}

export function getAuditLogs(): Promise<AuditLogEntry[]> {
  return request<AuditLogEntry[]>('/audit-logs');
}

export const apiClient = {
  getDemoRole,
  setDemoRole,
  getHealth,
  getAuthRoles,
  getRegions,
  getOffices,
  createOffice,
  getOfficeDetail,
  updateOffice,
  addOfficeEquipment,
  getReadings,
  createReading,
  importReadingsFile,
  recognizeMeterOcr,
  downloadReadingsExport,
  downloadImportTemplate,
  downloadAnomalyAct,
  updateAnomalyStatus,
  getPeriodComparison,
  checkVerifications,
  getTariffs,
  createTariff,
  updateTariff,
  getNetworkOverview,
  getOfficeBenchmark,
  getAnomalies,
  runWhatIfSimulation,
  getMaintenanceTasks,
  createMaintenanceTask,
  updateMaintenanceTask,
  getDictionaries,
  createDictionaryItem,
  createCustomField,
  sendAiChatMessage,
  getAuditLogs,
};
