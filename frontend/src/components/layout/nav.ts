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
  /** `service` — служебный блок под основными разделами, `hidden` — открывается только по ссылке. */
  group: 'main' | 'service' | 'hidden';
}

export const NAV_ITEMS: NavItem[] = [
  {
    path: '/',
    end: true,
    title: 'Сводка по сети',
    subtitle: 'Тепло, рейтинги и алерты служб',
    icon: LayoutDashboard,
    group: 'main',
  },
  {
    path: '/offices',
    title: 'Паспорта объектов',
    subtitle: 'Реестр и цифровые паспорта',
    icon: Building2,
    group: 'main',
  },
  {
    path: '/anomalies',
    title: 'Аномалии, Акты и окупаемость',
    subtitle: 'Инциденты, акты и «Что если»',
    icon: SlidersHorizontal,
    group: 'main',
  },
  {
    path: '/compare',
    title: 'Рейтинги и сравнение',
    subtitle: 'Отделения и периоды',
    icon: GitCompareArrows,
    group: 'main',
  },
  {
    path: '/readings',
    title: 'Показания и 1С',
    subtitle: 'Ежемесячный ввод, импорт и фото',
    icon: Gauge,
    group: 'main',
  },
  {
    path: '/maintenance',
    title: 'Работы АХД и поверки ПУ',
    subtitle: 'Ремонты по аномалиям и сроки поверки',
    icon: CalendarClock,
    group: 'service',
  },
  {
    path: '/admin',
    title: 'Тарифы и аудит ИБ',
    subtitle: 'Тарифы регионов и журнал действий',
    icon: Database,
    group: 'service',
  },
  {
    path: '/rounds',
    title: 'Обход отделения',
    subtitle: 'Показания и работы с телефона',
    icon: ScanLine,
    group: 'hidden',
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
