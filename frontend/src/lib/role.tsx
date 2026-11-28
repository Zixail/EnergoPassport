import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  AUTH_EXPIRED_EVENT,
  getAuthToken,
  getCurrentUser,
  getDemoRole,
  login as loginRequest,
  setAuthToken,
  setDemoRole,
} from '../api/client';
import type { RoleCode, UserProfile } from '../api/types';
import { useToast } from '../components/ui/Toast';
import { can as canRole, isOfficeInScope, type Action } from './permissions';

interface RoleContextValue {
  role: RoleCode;
  /** Пользователь, вошедший по паролю; `null` — демо-режим с переключателем ролей. */
  user: UserProfile | null;
  setRole: (role: RoleCode) => void;
  login: (username: string, password: string) => Promise<UserProfile>;
  logout: () => void;
  can: (action: Action) => boolean;
  /** Входит ли отделение в зону ответственности вошедшего пользователя. */
  inScope: (office: { id: number; region_id: number }) => boolean;
}

const RoleContext = createContext<RoleContextValue | null>(null);

/**
 * Кто сейчас работает в системе: роль из JWT после входа или демо-роль из шапки
 * (заголовок X-Demo-Role). При смене обновляет данные на экранах.
 */
export function RoleProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [demoRole, setDemoRoleState] = useState<RoleCode>(() => getDemoRole());
  const [user, setUser] = useState<UserProfile | null>(null);

  // Восстанавливаем вход после перезагрузки страницы
  useEffect(() => {
    if (!getAuthToken()) {
      return;
    }
    getCurrentUser()
      .then((profile) => {
        setUser(profile);
        void queryClient.invalidateQueries();
      })
      .catch(() => setAuthToken(null));
  }, [queryClient]);

  useEffect(() => {
    const onExpired = () => {
      setUser(null);
      toast.info('Сессия входа истекла. Включён демо-режим с выбором роли.');
      void queryClient.invalidateQueries();
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, [queryClient, toast]);

  const setRole = useCallback(
    (next: RoleCode) => {
      setDemoRole(next);
      setDemoRoleState(next);
      void queryClient.invalidateQueries();
    },
    [queryClient],
  );

  const login = useCallback(
    async (username: string, password: string) => {
      const result = await loginRequest(username, password);
      setAuthToken(result.access_token);
      setUser(result.user);
      void queryClient.invalidateQueries();
      return result.user;
    },
    [queryClient],
  );

  const logout = useCallback(() => {
    setAuthToken(null);
    setUser(null);
    void queryClient.invalidateQueries();
  }, [queryClient]);

  const role = user?.role ?? demoRole;
  const value = useMemo<RoleContextValue>(
    () => ({
      role,
      user,
      setRole,
      login,
      logout,
      can: (action) => canRole(role, action),
      inScope: (office) => isOfficeInScope(user, office),
    }),
    [role, user, setRole, login, logout],
  );

  return <RoleContext.Provider value={value}>{children}</RoleContext.Provider>;
}

export function useRole(): RoleContextValue {
  const ctx = useContext(RoleContext);
  if (!ctx) {
    throw new Error('useRole должен вызываться внутри RoleProvider');
  }
  return ctx;
}
