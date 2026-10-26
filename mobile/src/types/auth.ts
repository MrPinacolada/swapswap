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

/** SWAP 2.0, волна 1 (§1.1): галки экрана номера. Хэши документов клиент не шлёт — их считает
 * сервер. Mirrors backend `EntryConsentIn` (extra="forbid"). */
export interface EntryConsentIn {
  version: string;
  pd: boolean;
  terms: boolean;
  platform: 'ios' | 'android';
}

export interface VerifyIn {
  // Старый путь (B-08): вход без согласия, потом гейт и POST /users/me/consent. Клиент 2.0
  // шлёт галки экрана номера в `consent`; сервер пишет их при входе и отвечает
  // `consent_required: false`.
  phone: string;
  code: string;
  consent?: EntryConsentIn;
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

/** POST /auth/logout (зеркалит `LogoutIn` бэка). `all` — выйти на всех устройствах. */
export interface LogoutIn {
  refresh_token: string;
  all?: boolean;
}

/** B-07: POST /auth/refresh — rotated tokens. No is_new_user/consent_required (login-only facts). */
export interface RefreshOut {
  access_token: string;
  refresh_token: string;
  token_type: string;
}
