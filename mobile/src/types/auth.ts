/** Mirrors backend schemas/auth.py. */

export interface RequestCodeIn {
  phone: string;
}

export interface RequestCodeOut {
  resend_in: number;
  dev_code: string | null; // populated ONLY in SMS dev mode (D-11)
  // D-11: канал доставки. voice = OTPcall (робот диктует код), flashcall = звонок-сброс
  // (код = последние 6 цифр номера звонящего) — СМС-фолбэк на стороне провайдера; dev = код в UI.
  channel: 'voice' | 'flashcall' | 'dev';
}

export interface VerifyIn {
  // No consent here (B-08): we authenticate first, then capture consent post-login via
  // POST /users/me/consent. The server returns `consent_required` so the gate knows to show.
  phone: string;
  code: string;
}

export interface TokenOut {
  access_token: string;
  refresh_token: string;
  token_type: string;
  is_new_user: boolean;
  /** B-08: true → show the post-login ConsentGate. GET /users/me is authoritative thereafter. */
  consent_required: boolean;
  /** QS-L3: true when the verified phone belongs to a SOFT-DELETED account — no tokens are issued.
   * Confirm «Восстановить аккаунт?» then POST /auth/reactivate with the ticket. */
  reactivation_required?: boolean;
  reactivation_ticket?: string | null;
}

export interface ReactivateIn {
  ticket: string;
}

export interface RefreshIn {
  refresh_token: string;
}

/** B-07: POST /auth/refresh — rotated tokens. No is_new_user/consent_required (login-only facts). */
export interface RefreshOut {
  access_token: string;
  refresh_token: string;
  token_type: string;
}
