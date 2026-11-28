import { useState } from 'react';
import { ShieldAlert, ShieldCheck } from 'lucide-react';
import { DEMO_ROLES, type AuditLogEntry } from '../../api/types';
import { useAuditLogs } from '../../hooks/queries';
import { ANTIFRAUD_REASON_LABELS, isAntifraud } from '../../lib/antifraud';
import { errorMessage } from '../../lib/errors';
import { formatDecimal, formatPeriod } from '../../lib/format';
import { useRole } from '../../lib/role';
import { AUDIT_ACTION_LABELS, AUDIT_ENTITY_LABELS, AUDIT_USER_LABELS, labelOf } from '../../lib/labels';
import { CheckboxField } from '../ui/Controls';
import { Card } from '../ui/Card';
import { EmptyState, Skeleton } from '../ui/States';

function roleLabel(code: string): string {
  return DEMO_ROLES.find((r) => r.code === code)?.label ?? (code === 'anonymous' ? 'Неавторизованный запрос' : code);
}

function formatAuditActor(log: AuditLogEntry): string {
  if (AUDIT_USER_LABELS[log.username]) {
    return AUDIT_USER_LABELS[log.username];
  }
  // Не выводим произвольные строки неуспешного ввода логина с публичного стенда
  if (log.action === 'auth_login_failed' && log.user_role === 'anonymous') {
    return 'Неизвестная учётная запись';
  }
  return log.username;
}

function fmtDiffNum(val: unknown): string {
  const num = Number(val);
  return Number.isFinite(num) ? formatDecimal(num, 2) : String(val);
}

/** Пояснение к антифрод-записи по данным diff_json. */
function fraudDetails(log: AuditLogEntry): string | null {
  const diff = log.diff_json ?? {};
  if (log.action === 'antifraud_reading_tampering') {
    const reasons = Array.isArray(diff.reasons)
      ? diff.reasons.map((code) => labelOf(ANTIFRAUD_REASON_LABELS, String(code))).join(', ')
      : '';
    const change =
      diff.old_reading_value !== undefined && diff.old_reading_value !== null
        ? ` Показание: ${fmtDiffNum(diff.old_reading_value)} → ${fmtDiffNum(diff.new_reading_value)}.`
        : '';
    const period = typeof diff.period === 'string' ? ` Период: ${formatPeriod(diff.period)}.` : '';
    return `Причины: ${reasons || 'не указаны'}.${change}${period}`;
  }
  if (log.action === 'antifraud_fast_closure') {
    const seconds = Number(diff.elapsed_seconds ?? 0);
    return `Работа закрыта через ${Math.round(seconds)} с после создания при нормативе ${String(diff.min_repair_minutes)} мин.`;
  }
  return null;
}

/** Журнал аудита ИБ: понятные названия действий и подсветка антифрод-срабатываний. */
export function AuditLogPanel() {
  const { can } = useRole();
  const allowed = can('audit:read');
  const audit = useAuditLogs(allowed);
  const [onlyFraud, setOnlyFraud] = useState(false);
  const all = allowed ? (audit.data ?? []) : [];
  const fraudCount = all.filter((log) => isAntifraud(log.action)).length;
  const logs = onlyFraud ? all.filter((log) => isAntifraud(log.action)) : all;

  return (
    <Card>
      <div className="flex items-center gap-2">
        <ShieldCheck className="h-5 w-5 text-post-blue" />
        <h2 className="text-base font-semibold">Журнал аудита ИБ</h2>
      </div>
      <p className="mt-1 text-xs text-slate-500">
        Неизменяемый след действий операторов, правок паспортов, показаний и справочников
      </p>

      {!allowed && (
        <p className="mt-3 rounded-lg bg-post-light px-3 py-2 text-xs text-post-navy">
          Журнал аудита доступен ролям «Администратор» и «Служба эксплуатации / СБ / ИТ». Переключите
          роль в шапке.
        </p>
      )}
      {allowed && audit.isError && (
        <div className="mt-3 rounded-xl border border-blue-200 bg-post-light p-3 text-xs text-post-navy">
          {errorMessage(audit.error, 'Не удалось загрузить журнал аудита.')}
        </div>
      )}

      {allowed && audit.isSuccess && (
        <CheckboxField
          className="mt-3"
          label={`Только антифрод (${fraudCount})`}
          checked={onlyFraud}
          onChange={(e) => setOnlyFraud(e.target.checked)}
        />
      )}

      {audit.isLoading && <Skeleton className="mt-3 h-32" />}

      <div className="mt-3 max-h-[420px] divide-y divide-post-border overflow-y-auto pr-1">
        {logs.map((log) => {
          const fraud = isAntifraud(log.action);
          const details = fraudDetails(log);
          const showEntity = !(log.entity_type === 'user' && !log.entity_id);
          return (
            <div
              key={log.id}
              className={`py-2.5 text-xs ${
                fraud ? 'my-1 rounded-lg bg-rose-50/70 px-2.5' : ''
              }`}
            >
              <div className="flex items-start justify-between gap-2 font-medium">
                <span className={`flex items-start gap-1.5 ${fraud ? 'text-rose-800' : 'text-post-black'}`}>
                  {fraud && <ShieldAlert className="mt-px h-3.5 w-3.5 shrink-0" />}
                  <span>
                    {labelOf(AUDIT_ACTION_LABELS, log.action)}
                    {showEntity && (
                      <span className="font-normal text-post-metal">
                        {' '}
                        · {labelOf(AUDIT_ENTITY_LABELS, log.entity_type)}
                        {log.entity_id ? ` #${log.entity_id}` : ''}
                      </span>
                    )}
                  </span>
                </span>
                <span className="shrink-0 text-right text-post-metal">{roleLabel(log.user_role)}</span>
              </div>
              {details && <div className="mt-1 text-rose-900">{details}</div>}
              <div className="mt-0.5 text-[11px] text-post-metal">
                {new Date(log.timestamp).toLocaleString('ru-RU')} · {formatAuditActor(log)}
              </div>
            </div>
          );
        })}
        {allowed && audit.isSuccess && logs.length === 0 && (
          <EmptyState
            title={onlyFraud ? 'Антифрод-срабатываний нет' : 'Записей в журнале аудита пока нет'}
          />
        )}
      </div>
    </Card>
  );
}
