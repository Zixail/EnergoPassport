import { useState } from 'react';
import { CheckCircle2 } from 'lucide-react';
import type { MaintenanceTask } from '../../api/types';
import { useUpdateTask, useOffices } from '../../hooks/queries';
import { MIN_REPAIR_MINUTES } from '../../lib/antifraud';
import { todayIso } from '../../lib/dates';
import { errorMessage } from '../../lib/errors';
import { useRole } from '../../lib/role';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';
import { useToast } from '../ui/Toast';

/**
 * Отметка «Выполнено». Для ремонтов и работ по аномалиям сначала просит подтверждение:
 * слишком быстрое закрытие бэкенд фиксирует для службы безопасности (антифрод AF-2).
 */
export function CompleteTaskButton({ task, size = 'sm' }: { task: MaintenanceTask; size?: 'sm' | 'md' }) {
  const { can, inScope } = useRole();
  const offices = useOffices();
  const office = offices.data?.find((o) => o.id === task.office_id);
  // Вошедший по паролю пользователь отмечает работы только в своей зоне ответственности
  const allowed = can('maintenance:update') && (!office || inScope(office));
  const toast = useToast();
  const updateTask = useUpdateTask();
  const [confirmOpen, setConfirmOpen] = useState(false);

  const complete = () => {
    setConfirmOpen(false);
    updateTask.mutate(
      { taskId: task.id, payload: { status: 'done', completed_date: todayIso() } },
      {
        onSuccess: () => toast.success('Работа отмечена выполненной'),
        onError: (err) => toast.error(errorMessage(err, 'Не удалось обновить статус задачи')),
      },
    );
  };

  return (
    <>
      <Button
        variant="success"
        size={size}
        disabled={!allowed}
        title={allowed ? undefined : 'Отделение вне вашей зоны ответственности или роль не позволяет'}
        loading={updateTask.isPending}
        onClick={() => {
          if (task.task_type === 'repair' || task.linked_anomaly_id) {
            setConfirmOpen(true);
          } else {
            complete();
          }
        }}
        icon={<CheckCircle2 className="h-3.5 w-3.5" />}
      >
        Выполнено
      </Button>

      <Modal
        open={confirmOpen}
        title="Подтвердите выполнение"
        onClose={() => setConfirmOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmOpen(false)}>
              Отмена
            </Button>
            <Button onClick={complete}>Работа выполнена</Button>
          </>
        }
      >
        <p className="text-sm text-slate-700">
          <b>
            ОПС {task.postal_code}: {task.title}
          </b>
        </p>
        <p className="mt-2 text-sm text-slate-600">
          Ремонты и работы по аномалиям, закрытые раньше чем через {MIN_REPAIR_MINUTES} минут после
          создания, считаются подозрительными: система запишет это в журнал и передаст службе
          безопасности. Отмечайте только фактически выполненные работы.
        </p>
      </Modal>
    </>
  );
}
