/**
 * Слой данных: хуки react-query поверх `src/api/client.ts`.
 * Ключи запросов — в одном месте, чтобы после записи данных обновлять нужные экраны.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  getAnomalies,
  getAuditLogs,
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
  updateMaintenanceTask,
} from '../api/client';
import type {
  AnomaliesFilterParams,
  MaintenanceFilterParams,
  MaintenanceTaskUpdate,
  OfficesFilterParams,
  OverviewFilterParams,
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

export function useReadings(filters?: ReadingsFilterParams) {
  return useQuery({
    queryKey: [...queryKeys.readings, filters ?? {}],
    queryFn: () => getReadings(filters),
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
export function useAuditLogs() {
  return useQuery({
    queryKey: queryKeys.auditLogs,
    queryFn: getAuditLogs,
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
      void queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      void queryClient.invalidateQueries({ queryKey: queryKeys.overview });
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
    },
  });
}

export function useOcr() {
  return useMutation({ mutationFn: (file: File) => recognizeMeterOcr(file) });
}

export function useWhatIf() {
  return useMutation({ mutationFn: (payload: WhatIfRequest) => runWhatIfSimulation(payload) });
}
