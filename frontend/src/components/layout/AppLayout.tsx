import { Suspense, useCallback, useMemo, useRef, useState } from 'react';
import { NavLink, Outlet, useMatch } from 'react-router-dom';
import { Download, LogIn, LogOut, Menu, MessageSquareText, X } from 'lucide-react';
import { downloadReadingsExport } from '../../api/client';
import { DEMO_ROLES, type RoleCode } from '../../api/types';
import { cleanDisplayText } from '../../lib/format';
import { useRole } from '../../lib/role';
import { AiAssistantDrawer } from '../AiAssistantDrawer';
import { AiContext, type AiAskRequest } from '../ai/AiContext';
import { LoginModal } from '../auth/LoginModal';
import { Button } from '../ui/Button';
import { Skeleton } from '../ui/States';
import { useToast } from '../ui/Toast';
import { Logo } from './Logo';
import { MobileTabBar } from './MobileTabBar';
import { NAV_ITEMS, type NavItem } from './nav';

const HEADER_BUTTON =
  'inline-flex min-h-[36px] items-center gap-1.5 rounded-[8px] bg-post-surface px-3 py-1.5 text-xs font-medium text-post-black transition hover:bg-[#E4E6F5]';

/** Общий каркас в эстетике портала pochta.ru: чистая белая шапка, лаконичное меню и рабочая область. */
export function AppLayout() {
  const { role, user, setRole, logout, can } = useRole();
  const toast = useToast();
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
  const canExport = can('export:readings');

  const handleExport = () => {
    downloadReadingsExport({ format: 'xlsx' }).catch((err: unknown) =>
      toast.error(err instanceof Error ? err.message : 'Ошибка выгрузки для 1С'),
    );
  };

  const renderNavLink = (item: NavItem) => {
    const Icon = item.icon;
    return (
      <NavLink
        key={item.path}
        to={item.path}
        end={item.end}
        onClick={() => setMobileMenuOpen(false)}
        className={({ isActive }) =>
          `flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm transition ${
            isActive
              ? 'bg-post-light font-semibold text-post-navy'
              : 'font-medium text-post-black hover:bg-post-surface'
          }`
        }
      >
        {({ isActive }) => (
          <>
            <Icon className={`h-[18px] w-[18px] shrink-0 ${isActive ? 'text-post-blue' : 'text-post-metal'}`} />
            <span className="truncate">{item.title}</span>
          </>
        )}
      </NavLink>
    );
  };

  return (
    <AiContext.Provider value={aiValue}>
      <div className="flex min-h-screen flex-col bg-post-canvas text-post-black">
        <header className="z-30 bg-white text-post-black shadow-header sm:sticky sm:top-0">
          <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2 px-3 py-3 sm:gap-3 sm:px-4 sm:py-3.5 lg:px-6">
            <div className="flex min-w-0 items-center gap-2.5 sm:gap-3.5">
              <button
                type="button"
                onClick={() => setMobileMenuOpen(true)}
                className="rounded-[8px] p-2 text-post-black hover:bg-post-surface lg:hidden"
                aria-label="Открыть навигацию"
              >
                <Menu className="h-5 w-5" />
              </button>

              <Logo />
              <span aria-hidden="true" className="h-5 w-px shrink-0 bg-post-inputBorder" />
              <span className="truncate text-[16px] font-bold tracking-[-0.02em] text-post-black sm:text-[18px]">
                ЭнергоПаспорт
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {user ? (
                <>
                  <span
                    className="hidden max-w-[240px] truncate rounded-[8px] bg-post-surface px-3 py-2 text-xs text-post-black md:inline"
                    title={cleanDisplayText(user.full_name)}
                  >
                    <b>{cleanDisplayText(user.full_name) || user.username}</b> · {activeRoleMeta.label}
                  </span>
                  <button type="button" onClick={logout} className={HEADER_BUTTON}>
                    <LogOut className="h-4 w-4 text-post-metal" />
                    Выйти
                  </button>
                </>
              ) : (
                <>
                  <label className="flex min-h-[36px] items-center gap-1.5 rounded-[8px] bg-post-surface px-2.5 py-1 text-xs">
                    <span className="hidden text-post-metal md:inline">Роль:</span>
                    <select
                      aria-label="Демо-роль"
                      value={role}
                      onChange={(e) => setRole(e.target.value as RoleCode)}
                      className="max-w-[160px] rounded-[6px] bg-transparent py-1 pr-1 text-xs font-medium text-post-black focus:outline-none sm:max-w-none"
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
                    <LogIn className="h-4 w-4 text-post-metal" />
                    <span className="hidden sm:inline">Войти</span>
                  </button>
                </>
              )}

              <Button
                variant="secondary"
                size="sm"
                onClick={handleExport}
                disabled={!canExport}
                title={
                  canExport
                    ? 'Выгрузка в Excel для 1С; CSV и отбор — в разделе «Показания и 1С»'
                    : 'Выгрузка недоступна для выбранной роли'
                }
                icon={<Download className="h-4 w-4" />}
                className="hidden min-h-[36px] sm:inline-flex"
              >
                Выгрузка 1С
              </Button>

              <button
                type="button"
                onClick={() => setAiDrawerOpen(true)}
                aria-label="Ассистент"
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-[8px] bg-post-blue px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-post-navy active:bg-post-active"
              >
                <MessageSquareText className="h-4 w-4" />
                <span className="hidden sm:inline">Помощник</span>
              </button>
            </div>
          </div>
        </header>

        <div className="mx-auto flex w-full max-w-[1440px] flex-1">
          {mobileMenuOpen && (
            <div
              className="fixed inset-0 z-40 bg-slate-900/35 lg:hidden"
              onClick={() => setMobileMenuOpen(false)}
            />
          )}
          <aside
            className={`${
              mobileMenuOpen ? 'block' : 'hidden'
            } fixed inset-y-0 left-0 z-40 w-64 overflow-y-auto border-r border-post-border bg-white px-3 py-4 shadow-lg lg:static lg:z-auto lg:block lg:w-60 lg:shrink-0 lg:overflow-visible lg:shadow-none`}
          >
            <button
              type="button"
              onClick={() => setMobileMenuOpen(false)}
              className="mb-2 ml-auto block rounded-lg p-1.5 text-post-metal hover:bg-post-surface lg:hidden"
              aria-label="Закрыть навигацию"
            >
              <X className="h-5 w-5" />
            </button>

            <nav aria-label="Разделы системы">
              <div className="space-y-0.5">
                {NAV_ITEMS.filter((item) => item.group === 'main').map(renderNavLink)}
              </div>
              <div className="mb-1.5 mt-5 border-t border-post-border px-3 pt-4 text-[11px] font-medium text-post-metal">
                Эксплуатация и учёт
              </div>
              <div className="space-y-0.5">
                {NAV_ITEMS.filter((item) => item.group === 'service').map(renderNavLink)}
              </div>
            </nav>
          </aside>

          <main className="min-w-0 flex-1 p-3 pb-24 sm:p-6 sm:pb-24 lg:pb-8">
            <Suspense fallback={<Skeleton className="h-64" />}>
              <Outlet />
            </Suspense>
            <footer className="mt-10 border-t border-post-border pt-3 text-[11px] text-post-metal">
              АО «Почта России» · Демонстрационный стенд (адреса, ФИО и договорные реквизиты синтетические)
            </footer>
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
