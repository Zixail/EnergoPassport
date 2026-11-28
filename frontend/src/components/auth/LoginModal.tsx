import { useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { DEMO_ROLES, type RoleCode } from '../../api/types';
import { errorMessage } from '../../lib/errors';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { Field, Input } from '../ui/Field';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

/** Демо-учётные записи из сида бэкенда (пароль задаётся на сервере). */
const DEMO_ACCOUNTS: Array<{ username: string; role: RoleCode }> = [
  { username: 'operator_190013', role: 'office_staff' },
  { username: 'head_190013', role: 'office_manager' },
  { username: 'eng_service', role: 'maintenance_service' },
  { username: 'reg_director_nw', role: 'regional_manager' },
  { username: 'sys_admin', role: 'admin' },
];

export function LoginModal({ onClose }: { onClose: () => void }) {
  const { login } = useRole();
  const toast = useToast();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password) {
      setError('Введите логин и пароль');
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
          ? ' Вход по паролю работает, если на сервере задан DEMO_DEFAULT_PASSWORD.'
          : '';
      setError(errorMessage(err, 'Не удалось войти') + hint);
    } finally {
      setPending(false);
    }
  };

  return (
    <Modal
      open
      title="Вход в систему"
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Отмена
          </Button>
          <Button type="submit" form="login-form" loading={pending}>
            Войти
          </Button>
        </>
      }
    >
      <form id="login-form" onSubmit={handleSubmit} className="space-y-4" noValidate>
        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
            {error}
          </div>
        )}
        <Field label="Логин" required>
          <Input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} />
        </Field>
        <Field label="Пароль" required>
          <Input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <div>
          <div className="mb-1.5 text-xs font-semibold text-slate-600">Демо-учётные записи</div>
          <div className="flex flex-wrap gap-1.5">
            {DEMO_ACCOUNTS.map((account) => (
              <button
                key={account.username}
                type="button"
                onClick={() => setUsername(account.username)}
                className="rounded-full border border-blue-200 bg-white px-2.5 py-1 text-xs text-post-navy transition hover:border-post-blue hover:bg-post-light"
              >
                {DEMO_ROLES.find((r) => r.code === account.role)?.label}
              </button>
            ))}
          </div>
        </div>
        <p className="text-[11px] text-slate-500">
          Без входа сервис работает в демо-режиме: роль выбирается в шапке.
        </p>
      </form>
    </Modal>
  );
}
