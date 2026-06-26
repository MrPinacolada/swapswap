import type { RequestCodeIn, RequestCodeOut, TokenOut, VerifyIn } from '../types/auth';
import { api } from './client';

export function requestCode(body: RequestCodeIn): Promise<RequestCodeOut> {
  return api<RequestCodeOut>('/auth/request-code', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function verify(body: VerifyIn): Promise<TokenOut> {
  return api<TokenOut>('/auth/verify', { method: 'POST', body: JSON.stringify(body) });
}
