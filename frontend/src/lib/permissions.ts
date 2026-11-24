/**
 * Права ролей на действия в интерфейсе.
 *
 * Источник истины — `require_roles(...)` в `backend/app/routers/*.py`
 * (а не список permissions в `/auth/roles`, он расходится с реальной проверкой).
 * При изменении прав на бэкенде эту таблицу нужно синхронизировать.
 */
import type { RoleCode } from '../api/types';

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
