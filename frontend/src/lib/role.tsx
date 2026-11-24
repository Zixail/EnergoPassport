import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { getDemoRole, setDemoRole } from '../api/client';
import type { RoleCode } from '../api/types';
import { can as canRole, type Action } from './permissions';

interface RoleContextValue {
  role: RoleCode;
  setRole: (role: RoleCode) => void;
  can: (action: Action) => boolean;
}

const RoleContext = createContext<RoleContextValue | null>(null);

/** Хранит активную демо-роль (заголовок X-Demo-Role) и обновляет данные при её смене. */
export function RoleProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [role, setRoleState] = useState<RoleCode>(() => getDemoRole());

  const setRole = useCallback(
    (next: RoleCode) => {
      setDemoRole(next);
      setRoleState(next);
      void queryClient.invalidateQueries();
    },
    [queryClient],
  );

  const value = useMemo<RoleContextValue>(
    () => ({ role, setRole, can: (action) => canRole(role, action) }),
    [role, setRole],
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
