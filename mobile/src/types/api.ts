/** Mirrors the backend unified error envelope (app/core/errors.py). */
export interface ApiError {
  error: string;
  message: string;
  status_code: number;
}
