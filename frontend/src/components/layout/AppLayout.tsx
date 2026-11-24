import { useState } from 'react';
import { NavLink, Outlet, useMatch } from 'react-router-dom';
import { Bot, Download, Menu, UserCheck, X } from 'lucide-react';
import { downloadReadingsExport } from '../../api/client';
import { DEMO_ROLES, type RoleCode } from '../../api/types';
import { useHealth } from '../../hooks/queries';
import { useRole } from '../../lib/role';
import { AiAssistantDrawer } from '../AiAssistantDrawer';
import { Button } from '../ui/Button';
import { useToast } from '../ui/Toast';
import { NAV_ITEMS } from './nav';

/** Общий каркас: фирменная шапка, боковая навигация, рабочая область и панель ИИ-помощника. */
export function AppLayout() {
  const { role, setRole, can } = useRole();
  const toast = useToast();
  const health = useHealth();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [aiDrawerOpen, setAiDrawerOpen] = useState(false);

  const officeMatch = useMatch('/offices/:officeId');
  const selectedOfficeId = officeMatch?.params.officeId
    ? Number(officeMatch.params.officeId)
    : undefined;

  const activeRoleMeta = DEMO_ROLES.find((r) => r.code === role) ?? DEMO_ROLES[3];
  const apiOk = health.data?.status === 'ok';
  const canExport = can('export:readings');

  const handleExport = () => {
    downloadReadingsExport({ format: 'csv' }).catch((err: unknown) =>
      toast.error(err instanceof Error ? err.message : 'Ошибка экспорта CSV'),
    );
  };

  return (
    <div className="flex min-h-screen flex-col bg-post-surface text-slate-900">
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

            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white font-bold text-post-blue shadow-sm">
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
              title="Статус соединения с API (/api/v1/health)"
            >
              <span
                className={`h-2 w-2 rounded-full ${apiOk ? 'bg-emerald-400' : 'bg-amber-400'}`}
              />
              <span>
                {apiOk ? `API: ${health.data?.llm_provider}` : 'API недоступен'}
              </span>
            </div>

            {/* Переключатель 5 ролей (X-Demo-Role) */}
            <label className="flex items-center gap-2 rounded-lg bg-white/10 px-2.5 py-1.5 text-xs">
              <UserCheck className="h-4 w-4 shrink-0 text-blue-200" />
              <span className="hidden text-blue-100 md:inline">Роль:</span>
              <select
                value={role}
                onChange={(e) => setRole(e.target.value as RoleCode)}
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
        <aside
          className={`${
            mobileMenuOpen ? 'block' : 'hidden'
          } fixed inset-y-0 left-0 top-[64px] z-20 w-72 overflow-y-auto border-r border-slate-200 bg-white p-4 shadow-lg lg:static lg:block lg:w-72 lg:shrink-0 lg:overflow-visible lg:shadow-none`}
        >
          <div className="mb-4 rounded-xl border border-amber-200/60 bg-post-warm p-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-post-navy">
              Активный профиль
            </div>
            <div className="mt-0.5 text-sm font-semibold text-slate-900">
              {activeRoleMeta.label}
            </div>
            <p className="mt-1 text-xs text-slate-600">{activeRoleMeta.shortHint}</p>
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

        <main className="min-w-0 flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>

      <AiAssistantDrawer
        isOpen={aiDrawerOpen}
        onClose={() => setAiDrawerOpen(false)}
        selectedOfficeId={selectedOfficeId}
      />
    </div>
  );
}
