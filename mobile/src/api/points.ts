import type { Balance } from '../types/points';
import { api } from './client';

export function getBalance(): Promise<Balance> {
  return api<Balance>('/points/balance');
}
