import { useEffect, useMemo, useRef, useState } from 'react';
import { ExternalLink, FileSpreadsheet, Printer } from 'lucide-react';
import { downloadAnomalyAct, fetchAnomalyActHtml, openAnomalyActPrintView } from '../../api/client';
import type { AnomalyRecommendation } from '../../api/types';
import { errorMessage } from '../../lib/errors';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';
import { ErrorState, Skeleton } from '../ui/States';
import { useToast } from '../ui/Toast';

interface ActPreviewModalProps {
  item: AnomalyRecommendation;
  onClose: () => void;
}

export function ActPreviewModal({ item, onClose }: ActPreviewModalProps) {
  const toast = useToast();
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [html, setHtml] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadAct = () => {
    setLoading(true);
    setError(null);
    fetchAnomalyActHtml(item.id)
      .then((doc) => {
        setHtml(doc);
        setLoading(false);
      })
      .catch((err: unknown) => {
        setError(errorMessage(err, 'Не удалось загрузить печатную форму Акта'));
        setLoading(false);
      });
  };

  useEffect(() => {
    loadAct();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.id]);

  const embeddedHtml = useMemo(() => {
    if (!html) return '';
    return html.replace('</head>', '<style>.toolbar{display:none!important;}.sheet{margin:14px auto!important;}</style></head>');
  }, [html]);

  const handlePrint = () => {
    const win = iframeRef.current?.contentWindow;
    if (win) {
      win.focus();
      win.print();
    }
  };

  const handleOpenTab = () => {
    openAnomalyActPrintView(item.id).catch((err: unknown) =>
      toast.error(errorMessage(err, 'Не удалось открыть Акт в новой вкладке')),
    );
  };

  const handleDownloadXlsx = () => {
    downloadAnomalyAct(item.id, 'xlsx').catch((err: unknown) =>
      toast.error(errorMessage(err, 'Не удалось скачать Акт Excel')),
    );
  };

  return (
    <Modal
      open
      size="xl"
      title={`Печатный Акт A4 · ОПС ${item.postal_code}`}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" size="sm" onClick={onClose}>
            Закрыть
          </Button>
          <Button
            variant="secondary"
            size="sm"
            icon={<FileSpreadsheet className="h-3.5 w-3.5" />}
            onClick={handleDownloadXlsx}
          >
            Скачать Excel
          </Button>
          <Button
            variant="secondary"
            size="sm"
            icon={<ExternalLink className="h-3.5 w-3.5" />}
            onClick={handleOpenTab}
          >
            В новой вкладке
          </Button>
          <Button
            size="sm"
            icon={<Printer className="h-3.5 w-3.5" />}
            onClick={handlePrint}
            disabled={!html}
          >
            Печать / Сохранить в PDF
          </Button>
        </>
      }
    >
      {loading && (
        <div className="space-y-3 py-4">
          <Skeleton className="h-12" />
          <Skeleton className="h-64" />
          <Skeleton className="h-36" />
        </div>
      )}
      {!loading && error && <ErrorState message={error} onRetry={loadAct} />}
      {!loading && !error && html && (
        <iframe
          ref={iframeRef}
          title={`Печатный Акт по ОПС ${item.postal_code}`}
          srcDoc={embeddedHtml}
          className="h-[70vh] w-full rounded-xl border border-post-border bg-[#F2F2FA]"
        />
      )}
    </Modal>
  );
}
