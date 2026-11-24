/** Текст ошибки для пользователя из любого исключения. */
export function errorMessage(
  error: unknown,
  fallback = 'Не удалось выполнить запрос к API (/api/v1).',
): string {
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}
