/** Mirrors the backend unified error envelope (app/core/errors.py). */
export interface ApiError {
  error: string;
  message: string;
  status_code: number;
  /** Необязательный структурный довесок к ошибке (новый бэк): `{need, free, committed}` у
   * `insufficient_points`, `{mine}` у `already_requested`. Старый бэк поля не шлёт; клиент
   * обязан работать и без него. */
  details?: Record<string, unknown> | null;
}
