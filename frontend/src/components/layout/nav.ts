import type { ComponentType } from 'react';
import {
  Building2,
  CalendarClock,
  Database,
  Gauge,
  GitCompareArrows,
  LayoutDashboard,
  ScanLine,
  SlidersHorizontal,
} from 'lucide-react';

export interface NavItem {
  path: string;
  end?: boolean;
  title: string;
  subtitle: string;
  icon: ComponentType<{ className?: string }>;
}

export const NAV_ITEMS: NavItem[] = [
  {
    path: '/',
    end: true,
    title: '1. Сводка сети и регионы',
    subtitle: 'КПЭ, затраты и алерты служб',
    icon: LayoutDashboard,
  },
  {
    path: '/offices',
    title: '2. Реестр и Цифровой паспорт ОПС',
    subtitle: 'Карточки зданий, техника, счётчики',
    icon: Building2,
  },
  {
    path: '/readings',
    title: '3. Показания и OCR квитанций',
    subtitle: 'Ручной ввод, Excel/CSV и фото',
    icon: Gauge,
  },
  {
    path: '/anomalies',
    title: '4. Аномалии и симулятор «Что если»',
    subtitle: 'Эффект в ₽ и масштаб 30 000 ОПС',
    icon: SlidersHorizontal,
  },
  {
    path: '/compare',
    title: '5. Сравнение и динамика',
    subtitle: 'Отделения между собой и по месяцам',
    icon: GitCompareArrows,
  },
  {
    path: '/maintenance',
    title: '6. Календарь ТО, уборок и поверок',
    subtitle: 'Контроль подрядчиков и сроков',
    icon: CalendarClock,
  },
  {
    path: '/admin',
    title: '7. Гибкие справочники и Аудит ИБ',
    subtitle: 'No-Code поля и журнал действий',
    icon: Database,
  },
  {
    path: '/rounds',
    title: '8. Обход отделения',
    subtitle: 'Показания и работы с телефона',
    icon: ScanLine,
  },
];

export function findNavItem(pathname: string): NavItem | undefined {
  if (pathname === '/') {
    return NAV_ITEMS[0];
  }
  return NAV_ITEMS.slice(1).find(
    (item) => pathname === item.path || pathname.startsWith(`${item.path}/`),
  );
}
