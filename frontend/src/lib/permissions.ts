/**
 * Права ролей на действия в интерфейсе.
 *
 * Источник истины — `require_roles(...)` в `backend/app/routers/*.py`
 * (а не список permissions в `/auth/roles`, он расходится с реальной проверкой).
 * При изменении прав на бэкенде эту таблицу нужно синхронизировать.
 */
import type { RoleCode, UserProfile } from '../api/types';

export type Action =
  | 'office:create'
  | 'office:edit'
  | 'equipment:add'
  | 'reading:create'
  | 'reading:ocr'
  | 'reading:import'
  | 'export:readings'
  | 'maintenance:create'
  | 'maintenance:update'
  | 'verification:check'
  | 'anomaly:manage'
  | 'tariff:read'
  | 'tariff:manage'
  | 'dictionary:manage'
  | 'customfield:manage'
  | 'audit:read';

const ALL_ROLES: RoleCode[] = [
  'office_staff',
  'office_manager',
  'maintenance_service',
  'regional_manager',
  'admin',
];

const EDITORS: RoleCode[] = [
  'office_manager',
  'maintenance_service',
  'regional_manager',
  'admin',
];

const PERMISSIONS: Record<Action, RoleCode[]> = {
  'office:create': ['regional_manager', 'admin'],
  'office:edit': EDITORS,
  'equipment:add': EDITORS,
  'reading:create': ['office_staff', 'office_manager', 'regional_manager', 'admin'],
  'reading:ocr': ['office_staff', 'office_manager', 'regional_manager', 'admin'],
  'reading:import': EDITORS,
  'export:readings': EDITORS,
  'maintenance:create': EDITORS,
  'maintenance:update': ALL_ROLES,
  'verification:check': EDITORS,
  'anomaly:manage': ['maintenance_service', 'regional_manager', 'admin'],
  'tariff:read': ['maintenance_service', 'regional_manager', 'admin'],
  'tariff:manage': ['admin'],
  'dictionary:manage': ['admin'],
  'customfield:manage': ['admin'],
  'audit:read': ['maintenance_service', 'admin'],
};

export function can(role: RoleCode, action: Action): boolean {
  return PERMISSIONS[action].includes(role);
}

/** Какие роли имеют право на действие — для подсказок «доступно ролям…». */
export function rolesFor(action: Action): RoleCode[] {
  return PERMISSIONS[action];
}

/**
 * Зона ответственности вошедшего по паролю пользователя — как `assert_office_scope`
 * на бэкенде. В демо-режиме (без входа) ограничений нет.
 */
export function isOfficeInScope(
  user: UserProfile | null,
  office: { id: number; region_id: number },
): boolean {
  if (!user || user.role === 'admin' || user.role === 'maintenance_service') {
    return true;
  }
  const byRegion = user.region_id == null ? undefined : office.region_id === user.region_id;
  const byOffice = user.office_id == null ? undefined : office.id === user.office_id;
  const [first, second] = user.role === 'office_staff' ? [byOffice, byRegion] : [byRegion, byOffice];
  return first ?? second ?? true;
}
