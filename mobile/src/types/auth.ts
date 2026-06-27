/** Mirrors backend schemas/auth.py. */
import type { ConsentIn } from './legal';

export interface RequestCodeIn {
  phone: string;
}

export interface RequestCodeOut {
  resend_in: number;
  dev_code: string | null; // populated ONLY in SMS dev mode (D-11)
}

export interface VerifyIn {
  phone: string;
  code: string;
  /** 152-ФЗ consent gate — server rejects 422 if required flags / version don't pass. */
  consent: ConsentIn;
}

export interface TokenOut {
  access_token: string;
  refresh_token: string;
  token_type: string;
  is_new_user: boolean;
}
