/**
 * Слой данных: хуки react-query поверх `src/api/client.ts`.
 * Ключи запросов — в одном месте, чтобы после записи данных обновлять нужные экраны.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  addOfficeEquipment,
  checkVerifications,
  createTariff,
  getPeriodComparison,
  getTariffs,
  updateAnomalyStatus,
  updateTariff,
  createCustomField,
  createDictionaryItem,
  createMaintenanceTask,
  createOffice,
  createReading,
  getAnomalies,
  getAuditLogs,
  getDictionaries,
  getHealth,
  getMaintenanceTasks,
  getMlDiagnosticsOffice,
  getMlDiagnosticsSummary,
  getNetworkOverview,
  getOfficeBenchmark,
  getOfficeDetail,
  getOffices,
  getReadings,
  getRegions,
  importReadingsFile,
  recognizeMeterOcr,
  resetDemoStand,
  runWhatIfSimulation,
  updateMaintenanceTask,
  updateOffice,
} from '../api/client';
import type {
  AnomaliesFilterParams,
  AnomalyStatusUpdate,
  PeriodComparisonParams,
  TariffCreate,
  TariffUpdate,
  CustomFieldDefCreate,
  DemoResetRequest,
  DictionaryItemCreate,
  EquipmentCreate,
  MaintenanceFilterParams,
  MaintenanceTaskCreate,
  MaintenanceTaskUpdate,
  MeterReadingCreate,
  OfficesFilterParams,
  OverviewFilterParams,
  PostOfficeCreate,
  PostOfficeUpdate,
  ReadingsFilterParams,
  WhatIfRequest,
} from '../api/types';

export const queryKeys = {
  health: ['health'] as const,
  overview: ['overview'] as const,
  regions: ['regions'] as const,
  offices: ['offices'] as const,
  office: ['office'] as const,
  benchmark: ['benchmark'] as const,
  readings: ['readings'] as const,
  anomalies: ['anomalies'] as const,
  tasks: ['tasks'] as const,
  dictionaries: ['dictionaries'] as const,
  auditLogs: ['audit-logs'] as const,
  tariffs: ['tariffs'] as const,
  periods: ['period-comparison'] as const,
  mlDiagnostics: ['ml-diagnostics'] as const,
};

/* ================= Чтение ================= */

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: getHealth,
    retry: false,
    refetchInterval: 30_000,
  });
}

export function useOverview(params?: OverviewFilterParams) {
  return useQuery({
    queryKey: [...queryKeys.overview, params ?? {}],
    queryFn: () => getNetworkOverview(params),
  });
}

export function useRegions() {
  return useQuery({ queryKey: queryKeys.regions, queryFn: getRegions });
}

export function useOffices(filters?: OfficesFilterParams) {
  return useQuery({
    queryKey: [...queryKeys.offices, filters ?? {}],
    queryFn: () => getOffices(filters),
    placeholderData: keepPreviousData,
  });
}

export function useOffice(officeId?: number) {
  return useQuery({
    queryKey: [...queryKeys.office, officeId],
    queryFn: () => getOfficeDetail(officeId as number),
    enabled: officeId !== undefined,
  });
}

export function useBenchmark(officeId?: number) {
  return useQuery({
    queryKey: [...queryKeys.benchmark, officeId],
    queryFn: () => getOfficeBenchmark(officeId as number),
    enabled: officeId !== undefined,
    retry: false,
  });
}

export function useReadings(filters?: ReadingsFilterParams, enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.readings, filters ?? {}],
    queryFn: () => getReadings(filters),
    enabled,
  });
}

export function useAnomalies(filters?: AnomaliesFilterParams) {
  return useQuery({
    queryKey: [...queryKeys.anomalies, filters ?? {}],
    queryFn: () => getAnomalies(filters),
    placeholderData: keepPreviousData,
  });
}

export function useMaintenanceTasks(filters?: MaintenanceFilterParams) {
  return useQuery({
    queryKey: [...queryKeys.tasks, filters ?? {}],
    queryFn: () => getMaintenanceTasks(filters),
  });
}

export function useDictionaries() {
  return useQuery({ queryKey: queryKeys.dictionaries, queryFn: getDictionaries });
}

/** Журнал аудита доступен не всем ролям — ошибку 403 показываем без повторов. */
export function useAuditLogs(enabled = true) {
  return useQuery({
    queryKey: queryKeys.auditLogs,
    queryFn: getAuditLogs,
    enabled,
    retry: false,
  });
}

/** Тарифы видят не все роли, поэтому 403 не повторяем. */
export function useTariffs(enabled = true) {
  return useQuery({ queryKey: queryKeys.tariffs, queryFn: getTariffs, enabled, retry: false });
}

export function usePeriodComparison(params: PeriodComparisonParams) {
  return useQuery({
    queryKey: [...queryKeys.periods, params],
    queryFn: () => getPeriodComparison(params),
    placeholderData: keepPreviousData,
  });
}

export function useMlDiagnosticsSummary() {
  return useQuery({
    queryKey: [...queryKeys.mlDiagnostics, 'summary'],
    queryFn: getMlDiagnosticsSummary,
  });
}

export function useMlDiagnosticsOffice(officeId?: number) {
  return useQuery({
    queryKey: [...queryKeys.mlDiagnostics, 'office', officeId],
    queryFn: () => getMlDiagnosticsOffice(officeId as number),
    enabled: officeId !== undefined,
    retry: false,
  });
}

/* ================= Запись ================= */

export function useUpdateTask() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ taskId, payload }: { taskId: number; payload: MaintenanceTaskUpdate }) =>
      updateMaintenanceTask(taskId, payload),
    onSuccess: () => {
      // Быстрое закрытие ремонта может создать антифрод-инцидент, поэтому обновляем и аномалии
      for (const queryKey of [
        queryKeys.tasks,
        queryKeys.overview,
        queryKeys.anomalies,
        queryKeys.offices,
        queryKeys.office,
        queryKeys.auditLogs,
      ]) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
  });
}

export function useImportReadings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => importReadingsFile(file),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.readings });
      void queryClient.invalidateQueries({ queryKey: queryKeys.offices });
      void queryClient.invalidateQueries({ queryKey: queryKeys.office });
      void queryClient.invalidateQueries({ queryKey: queryKeys.anomalies });
      void queryClient.invalidateQueries({ queryKey: queryKeys.overview });
      void queryClient.invalidateQueries({ queryKey: queryKeys.mlDiagnostics });
    },
  });
}

export function useOcr() {
  return useMutation({ mutationFn: (file: File) => recognizeMeterOcr(file) });
}

export function useDemoReset() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload?: DemoResetRequest) => resetDemoStand(payload),
    onSuccess: () => {
      void queryClient.invalidateQueries();
    },
  });
}

/** После записи данных обновляем всё, что от них зависит: сводку, реестр, паспорт, аномалии. */
function useInvalidateAfterWrite() {
  const queryClient = useQueryClient();
  return (...keys: ReadonlyArray<readonly string[]>) => {
    for (const queryKey of keys) {
      void queryClient.invalidateQueries({ queryKey });
    }
  };
}

export function useCreateReading() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: (payload: MeterReadingCreate) => createReading(payload),
    onSuccess: () =>
      invalidate(
        queryKeys.readings,
        queryKeys.offices,
        queryKeys.office,
        queryKeys.benchmark,
        queryKeys.anomalies,
        queryKeys.overview,
        queryKeys.auditLogs,
        queryKeys.mlDiagnostics,
      ),
  });
}

export function useCreateOffice() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: (payload: PostOfficeCreate) => createOffice(payload),
    onSuccess: () => invalidate(queryKeys.offices, queryKeys.overview, queryKeys.mlDiagnostics),
  });
}

export function useUpdateOffice() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: ({ officeId, payload }: { officeId: number; payload: PostOfficeUpdate }) =>
      updateOffice(officeId, payload),
    onSuccess: () =>
      invalidate(
        queryKeys.offices,
        queryKeys.office,
        queryKeys.benchmark,
        queryKeys.overview,
        queryKeys.mlDiagnostics,
      ),
  });
}

export function useAddEquipment() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: ({ officeId, payload }: { officeId: number; payload: EquipmentCreate }) =>
      addOfficeEquipment(officeId, payload),
    onSuccess: () => invalidate(queryKeys.office, queryKeys.benchmark, queryKeys.mlDiagnostics),
  });
}

export function useCreateTask() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: (payload: MaintenanceTaskCreate) => createMaintenanceTask(payload),
    onSuccess: () => invalidate(queryKeys.tasks, queryKeys.overview),
  });
}

export function useCreateDictionaryItem() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: (payload: DictionaryItemCreate) => createDictionaryItem(payload),
    onSuccess: () => invalidate(queryKeys.dictionaries, queryKeys.auditLogs),
  });
}

export function useCreateCustomField() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: (payload: CustomFieldDefCreate) => createCustomField(payload),
    onSuccess: () => invalidate(queryKeys.dictionaries, queryKeys.auditLogs),
  });
}

export function useWhatIf() {
  return useMutation({ mutationFn: (payload: WhatIfRequest) => runWhatIfSimulation(payload) });
}

/** Смена статуса аномалии может создать задачу в журнале и меняет сводку. */
export function useUpdateAnomaly() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: ({ anomalyId, payload }: { anomalyId: number; payload: AnomalyStatusUpdate }) =>
      updateAnomalyStatus(anomalyId, payload),
    onSuccess: () =>
      invalidate(
        queryKeys.anomalies,
        queryKeys.overview,
        queryKeys.offices,
        queryKeys.office,
        queryKeys.tasks,
        queryKeys.auditLogs,
      ),
  });
}

export function useCheckVerifications() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: (daysAhead: number) => checkVerifications(daysAhead),
    onSuccess: () => invalidate(queryKeys.tasks, queryKeys.overview, queryKeys.auditLogs),
  });
}

export function useCreateTariff() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: (payload: TariffCreate) => createTariff(payload),
    onSuccess: () => invalidate(queryKeys.tariffs, queryKeys.auditLogs),
  });
}

export function useUpdateTariff() {
  const invalidate = useInvalidateAfterWrite();
  return useMutation({
    mutationFn: ({ tariffId, payload }: { tariffId: number; payload: TariffUpdate }) =>
      updateTariff(tariffId, payload),
    onSuccess: () => invalidate(queryKeys.tariffs, queryKeys.auditLogs),
  });
}
