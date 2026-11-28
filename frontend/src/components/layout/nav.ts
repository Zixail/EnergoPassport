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
    title: 'Сводка сети',
    subtitle: 'Показатели энергоэффективности по макрорегионам, УФПС и контурам ресурсов',
    icon: LayoutDashboard,
    group: 'main',
  },
  {
    path: '/offices',
    title: 'Паспорта объектов',
    subtitle: 'Технические характеристики зданий, тепловой контур, оборудование и приборы учёта',
    icon: Building2,
    group: 'main',
  },
  {
    path: '/anomalies',
    title: 'Аномалии и меры',
    subtitle: 'Выявленные отклонения расхода, печатные Акты ТСО/УК и расчёт окупаемости',
    icon: SlidersHorizontal,
    group: 'main',
  },
  {
    path: '/compare',
    title: 'Сравнение объектов',
    subtitle: 'Сопоставление удельных показателей отделений и динамики по периодам',
    icon: GitCompareArrows,
    group: 'main',
  },
  {
    path: '/readings',
    title: 'Показания и 1С',
    subtitle: 'Ежемесячный ввод показаний, пакетная загрузка таблиц и выгрузка в 1С',
    icon: Gauge,
    group: 'main',
  },
  {
    path: '/maintenance',
    title: 'Журнал работ',
    subtitle: 'Задачи эксплуатации АХД и контроль сроков метрологической поверки счётчиков',
    icon: CalendarClock,
    group: 'service',
  },
  {
    path: '/admin',
    title: 'Тарифы и аудит',
    subtitle: 'Региональные тарифы ресурсов, справочники и журнал действий пользователей',
    icon: Database,
    group: 'service',
  },
  {
    path: '/rounds',
    title: 'Обход отделения',
    subtitle: 'Ввод показаний по фото счётчика и отметка работ с мобильного устройства',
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
