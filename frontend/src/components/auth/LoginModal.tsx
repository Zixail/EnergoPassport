import { useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { DEMO_ROLES, type RoleCode } from '../../api/types';
import { errorMessage } from '../../lib/errors';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { Field, Input } from '../ui/Field';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

/** Демо-учётные записи из сида бэкенда. */
const DEMO_ACCOUNTS: Array<{ username: string; role: RoleCode }> = [
  { username: 'operator_190013', role: 'office_staff' },
  { username: 'head_190013', role: 'office_manager' },
  { username: 'eng_service', role: 'maintenance_service' },
  { username: 'reg_director_nw', role: 'regional_manager' },
  { username: 'sys_admin', role: 'admin' },
];

export function LoginModal({ onClose }: { onClose: () => void }) {
  const { role: activeRole, setRole, login } = useRole();
  const toast = useToast();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const passwordRef = useRef<HTMLInputElement | null>(null);

  const handleQuickDemoRole = (targetRole: RoleCode) => {
    const label = DEMO_ROLES.find((r) => r.code === targetRole)?.label ?? targetRole;
    setRole(targetRole);
    toast.success(`Активирована демо-роль: ${label}`);
    onClose();
  };

  const handlePickUsername = (loginName: string) => {
    setUsername(loginName);
    setError(null);
    passwordRef.current?.focus();
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password) {
      setError('Введите логин и корпоративный пароль (или выберите демо-роль выше без пароля)');
      return;
    }
    setPending(true);
    setError(null);
    try {
      const user = await login(username.trim(), password);
      toast.success(`Вы вошли: ${user.full_name}`);
      onClose();
    } catch (err) {
      const hint =
        err instanceof ApiError && err.status === 401
          ? ' Для демо-доступа без пароля нажмите на нужную роль выше.'
          : '';
      setError(errorMessage(err, 'Не удалось войти') + hint);
    } finally {
      setPending(false);
    }
  };

  return (
    <Modal
      open
      title="Вход и выбор роли"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Закрыть
          </Button>
          <Button type="submit" form="login-form" loading={pending}>
            Войти по паролю
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="rounded-xl bg-post-surface p-3.5">
          <div className="text-xs font-semibold text-post-black">
            Быстрый вход в демо-режиме (без пароля)
          </div>
          <p className="mt-0.5 text-[11px] text-post-metal">
            Нажмите на роль, чтобы сразу переключить права интерфейса:
          </p>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {DEMO_ACCOUNTS.map((account) => {
              const label = DEMO_ROLES.find((r) => r.code === account.role)?.label;
              const isCurrent = activeRole === account.role;
              return (
                <button
                  key={account.username}
                  type="button"
                  onClick={() => handleQuickDemoRole(account.role)}
                  className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                    isCurrent
                      ? 'border-post-blue bg-post-blue text-white'
                      : 'border-post-inputBorder bg-white text-post-black hover:border-post-blue hover:bg-post-light'
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </div>

        <form id="login-form" onSubmit={handleSubmit} className="space-y-3 border-t border-post-border pt-3.5" noValidate>
          <div className="text-xs font-semibold text-post-black">Вход по учётной записи (JWT)</div>
          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
              {error}
            </div>
          )}
          <Field
            label="Логин"
            required
            hint={
              <span>
                Учётные записи стенда:{' '}
                {DEMO_ACCOUNTS.map((acc, idx) => (
                  <span key={acc.username}>
                    {idx > 0 && ', '}
                    <button
                      type="button"
                      onClick={() => handlePickUsername(acc.username)}
                      className="font-medium text-post-navy hover:underline"
                    >
                      {acc.username}
                    </button>
                  </span>
                ))}
              </span>
            }
          >
            <Input
              autoComplete="username"
              value={username}
              placeholder="Например, sys_admin"
              onChange={(e) => {
                setUsername(e.target.value);
                setError(null);
              }}
            />
          </Field>
          <Field label="Пароль" required>
            <Input
              ref={passwordRef}
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => {
                setPassword(e.target.value);
                setError(null);
              }}
            />
          </Field>
        </form>
      </div>
    </Modal>
  );
}
