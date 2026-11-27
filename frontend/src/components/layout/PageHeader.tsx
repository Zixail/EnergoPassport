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
        <h1 className="text-2xl font-bold tracking-[-0.025em] text-post-black sm:text-[28px] sm:leading-[34px]">
          {item?.title}
        </h1>
        <p className="mt-0.5 text-sm text-post-metal">{item?.subtitle}</p>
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
