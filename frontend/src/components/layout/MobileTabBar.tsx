import { Building2, CalendarClock, LayoutDashboard, Menu, ScanLine } from 'lucide-react';
import { NavLink } from 'react-router-dom';

const TABS = [
  { path: '/', end: true, label: 'Сводка', icon: LayoutDashboard },
  { path: '/offices', end: false, label: 'Реестр', icon: Building2 },
  { path: '/rounds', end: false, label: 'Обход ПУ', icon: ScanLine },
  { path: '/maintenance', end: false, label: 'Работы', icon: CalendarClock },
];

/** Нижнее меню для телефона и планшета: главные действия под большим пальцем. */
export function MobileTabBar({ onMenu }: { onMenu: () => void }) {
  return (
    <nav
      aria-label="Быстрая навигация"
      className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-slate-200 bg-white pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      {TABS.map(({ path, end, label, icon: Icon }) => (
        <NavLink
          key={path}
          to={path}
          end={end}
          className={({ isActive }) =>
            `flex flex-col items-center gap-0.5 py-2 text-[11px] font-medium ${
              isActive ? 'text-post-blue' : 'text-slate-500'
            }`
          }
        >
          <Icon className="h-5 w-5" />
          {label}
        </NavLink>
      ))}
      <button
        type="button"
        onClick={onMenu}
        className="flex flex-col items-center gap-0.5 py-2 text-[11px] font-medium text-slate-500"
      >
        <Menu className="h-5 w-5" />
        Меню
      </button>
    </nav>
  );
}
