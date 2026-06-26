/** Mirrors backend schemas/interest.py. */
export type InterestStatus = 'ACTIVE' | 'CHOSEN' | 'REJECTED' | 'CANCELLED';

export interface BalanceDetail {
  available: number; // spendable now
  held: number; // frozen by ACTIVE interests
}

export interface InterestRead {
  id: number;
  item_id: number;
  status: InterestStatus;
  price_points: number;
  created_at: string;
  balance: BalanceDetail; // post-mutation balance, so the header updates in one round-trip
}
