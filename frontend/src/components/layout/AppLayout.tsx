import { Suspense, useCallback, useMemo, useRef, useState } from 'react';
import { NavLink, Outlet, useMatch } from 'react-router-dom';
import { Bot, Download, LogIn, LogOut, Menu, UserCheck, X } from 'lucide-react';
import { downloadReadingsExport } from '../../api/client';
import { DEMO_ROLES, type RoleCode } from '../../api/types';
import { useHealth } from '../../hooks/queries';
import { useRole } from '../../lib/role';
import { AiAssistantDrawer } from '../AiAssistantDrawer';
import { AiContext, type AiAskRequest } from '../ai/AiContext';
import { LoginModal } from '../auth/LoginModal';
import { Button } from '../ui/Button';
import { Skeleton } from '../ui/States';
import { useToast } from '../ui/Toast';
import { MobileTabBar } from './MobileTabBar';
import { NAV_ITEMS } from './nav';

const HEADER_BUTTON =
  'inline-flex items-center gap-1.5 rounded-lg border border-white/25 bg-white/10 px-3 py-2 text-xs font-medium text-white transition hover:bg-white/20';

/** Общий каркас: фирменная шапка, навигация, рабочая область и панель ИИ-помощника. */
export function AppLayout() {
  const { role, user, setRole, logout, can } = useRole();
  const toast = useToast();
  const health = useHealth();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [aiDrawerOpen, setAiDrawerOpen] = useState(false);
  const [aiRequest, setAiRequest] = useState<AiAskRequest | null>(null);
  const [loginOpen, setLoginOpen] = useState(false);
  const requestCounter = useRef(0);

  const officeMatch = useMatch('/offices/:officeId');
  const selectedOfficeId = officeMatch?.params.officeId
    ? Number(officeMatch.params.officeId)
    : undefined;

  const ask = useCallback((question: string, officeId?: number) => {
    requestCounter.current += 1;
    setAiRequest({ id: requestCounter.current, question, officeId });
    setAiDrawerOpen(true);
  }, []);
  const aiValue = useMemo(() => ({ ask }), [ask]);
  const closeAi = useCallback(() => setAiDrawerOpen(false), []);

  const activeRoleMeta = DEMO_ROLES.find((r) => r.code === role) ?? DEMO_ROLES[3];
  const apiOk = health.data?.status === 'ok';
  const canExport = can('export:readings');

  const handleExport = () => {
    downloadReadingsExport({ format: 'csv' }).catch((err: unknown) =>
      toast.error(err instanceof Error ? err.message : 'Ошибка экспорта CSV'),
    );
  };

  return (
    <AiContext.Provider value={aiValue}>
      <div className="flex min-h-screen flex-col bg-post-surface text-slate-900">
        {/* Фирменная шапка Почты России (#0055A5) */}
        <header className="z-30 bg-post-blue text-white shadow-md sm:sticky sm:top-0">
          <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:gap-3 sm:px-4 sm:py-3 lg:px-6">
            <div className="flex min-w-0 items-center gap-2 sm:gap-3">
              <button
                type="button"
                onClick={() => setMobileMenuOpen(true)}
                className="rounded-lg p-2 text-white hover:bg-white/15 lg:hidden"
                aria-label="Открыть навигацию"
              >
                <Menu className="h-5 w-5" />
              </button>

              <div className="hidden h-10 w-10 items-center justify-center rounded-xl bg-white font-bold text-post-blue shadow-sm sm:flex">
                ПЭ
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-base font-bold tracking-tight sm:text-lg">
                    Почта.ЭнергоПаспорт
                  </span>
                  <span className="hidden rounded-full bg-white/15 px-2.5 py-0.5 text-[11px] font-medium text-blue-100 sm:inline-block">
                    261-ФЗ • ИСО 50001
                  </span>
                </div>
                <p className="hidden text-xs text-blue-100 sm:block">
                  Цифровое управление энергоэффективностью сети ОПС
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {/* Индикатор связи с API */}
              <div
                className="hidden items-center gap-1.5 rounded-lg bg-post-navy/60 px-2.5 py-1.5 text-xs text-blue-100 xl:flex"
                title="Статус соединения с API (/api/v1/health)"
              >
                <span className={`h-2 w-2 rounded-full ${apiOk ? 'bg-emerald-400' : 'bg-amber-400'}`} />
                <span>{apiOk ? `API: ${health.data?.llm_provider}` : 'API недоступен'}</span>
              </div>

              {user ? (
                <>
                  <span
                    className="hidden max-w-[220px] truncate rounded-lg bg-white/10 px-2.5 py-2 text-xs md:inline"
                    title={user.full_name}
                  >
                    <b>{user.username}</b> · {activeRoleMeta.label}
                  </span>
                  <button type="button" onClick={logout} className={HEADER_BUTTON}>
                    <LogOut className="h-4 w-4" />
                    Выйти
                  </button>
                </>
              ) : (
                <>
                  {/* Переключатель 5 ролей (X-Demo-Role) */}
                  <label className="flex items-center gap-2 rounded-lg bg-white/10 px-2 py-1.5 text-xs">
                    <UserCheck className="h-4 w-4 shrink-0 text-blue-200" />
                    <span className="hidden text-blue-100 md:inline">Роль:</span>
                    <select
                      aria-label="Демо-роль"
                      value={role}
                      onChange={(e) => setRole(e.target.value as RoleCode)}
                      className="max-w-[150px] rounded bg-white px-2 py-1 text-xs font-semibold text-post-navy focus:outline-none sm:max-w-none"
                    >
                      {DEMO_ROLES.map((item) => (
                        <option key={item.code} value={item.code}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <button
                    type="button"
                    onClick={() => setLoginOpen(true)}
                    className={HEADER_BUTTON}
                    aria-label="Войти по логину"
                  >
                    <LogIn className="h-4 w-4" />
                    <span className="hidden sm:inline">Войти</span>
                  </button>
                </>
              )}

              {/* Выгрузка для 1С */}
              <Button
                variant="secondary"
                size="sm"
                onClick={handleExport}
                disabled={!canExport}
                title={
                  canExport
                    ? 'Выгрузка показаний в CSV для интеграции с 1С'
                    : 'Выгрузка недоступна для выбранной роли'
                }
                icon={<Download className="h-4 w-4" />}
                className="hidden !border-white/25 !bg-white/10 !text-white hover:!bg-white/20 sm:inline-flex"
              >
                CSV / 1С
              </Button>

              <button
                type="button"
                onClick={() => setAiDrawerOpen(true)}
                aria-label="ИИ-помощник"
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-3 py-2 text-xs font-semibold text-slate-950 shadow-sm transition hover:bg-amber-300"
              >
                <Bot className="h-4 w-4" />
                <span className="hidden sm:inline">ИИ-помощник</span>
              </button>
            </div>
          </div>
        </header>

        {/* Основной каркас: боковая панель + рабочая область */}
        <div className="mx-auto flex w-full max-w-[1440px] flex-1">
          {mobileMenuOpen && (
            <div
              className="fixed inset-0 z-40 bg-slate-900/40 lg:hidden"
              onClick={() => setMobileMenuOpen(false)}
            />
          )}
          <aside
            className={`${
              mobileMenuOpen ? 'block' : 'hidden'
            } fixed inset-y-0 left-0 z-40 w-72 overflow-y-auto border-r border-slate-200 bg-white p-4 shadow-lg lg:static lg:z-auto lg:block lg:w-72 lg:shrink-0 lg:overflow-visible lg:shadow-none`}
          >
            <button
              type="button"
              onClick={() => setMobileMenuOpen(false)}
              className="mb-2 ml-auto block rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 lg:hidden"
              aria-label="Закрыть навигацию"
            >
              <X className="h-5 w-5" />
            </button>

            <div className="mb-4 rounded-xl border border-amber-200/60 bg-post-warm p-3">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-post-navy">
                {user ? 'Вы вошли' : 'Демо-режим'}
              </div>
              <div className="mt-0.5 text-sm font-semibold text-slate-900">
                {user ? user.full_name : activeRoleMeta.label}
              </div>
              <p className="mt-1 text-xs text-slate-600">
                {user ? activeRoleMeta.label : activeRoleMeta.shortHint}
              </p>
            </div>

            <nav className="space-y-1.5" aria-label="Разделы системы">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.path}
                    to={item.path}
                    end={item.end}
                    onClick={() => setMobileMenuOpen(false)}
                    className={({ isActive }) =>
                      `flex w-full items-start gap-3 rounded-xl px-3 py-2.5 text-left transition ${
                        isActive
                          ? 'bg-post-blue text-white shadow-sm'
                          : 'text-slate-700 hover:bg-post-light hover:text-post-navy'
                      }`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <Icon
                          className={`mt-0.5 h-5 w-5 shrink-0 ${
                            isActive ? 'text-white' : 'text-post-blue'
                          }`}
                        />
                        <div>
                          <div className="text-sm font-semibold leading-snug">{item.title}</div>
                          <div className={`text-xs ${isActive ? 'text-blue-100' : 'text-slate-500'}`}>
                            {item.subtitle}
                          </div>
                        </div>
                      </>
                    )}
                  </NavLink>
                );
              })}
            </nav>
          </aside>

          <main className="min-w-0 flex-1 p-3 pb-24 sm:p-6 sm:pb-24 lg:pb-6">
            <Suspense fallback={<Skeleton className="h-64" />}>
              <Outlet />
            </Suspense>
          </main>
        </div>

        <MobileTabBar onMenu={() => setMobileMenuOpen(true)} />

        {loginOpen && <LoginModal onClose={() => setLoginOpen(false)} />}

        <AiAssistantDrawer
          isOpen={aiDrawerOpen}
          onClose={closeAi}
          selectedOfficeId={selectedOfficeId}
          request={aiRequest}
        />
      </div>
    </AiContext.Provider>
  );
}
