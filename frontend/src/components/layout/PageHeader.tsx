import type { ReactNode } from 'react';
import { RefreshCw } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { Button } from '../ui/Button';
import { findNavItem } from './nav';

interface PageHeaderProps {
  onRefresh?: () => void;
  refreshing?: boolean;
  actions?: ReactNode;
}

/** Заголовок страницы берётся из навигации, справа — «Обновить данные» и действия страницы. */
export function PageHeader({ onRefresh, refreshing = false, actions }: PageHeaderProps) {
  const { pathname } = useLocation();
  const item = findNavItem(pathname);

  return (
    <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">{item?.title}</h1>
        <p className="text-sm text-slate-500">{item?.subtitle}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {actions}
        {onRefresh && (
          <Button
            variant="secondary"
            size="sm"
            onClick={onRefresh}
            disabled={refreshing}
            icon={<RefreshCw className={`h-4 w-4 ${refreshing ? 'animate-spin' : ''}`} />}
          >
            Обновить данные
          </Button>
        )}
      </div>
    </div>
  );
}
