/** Mirrors backend schemas/points.py + models/enums.py (D-07 signs). */
export type PointsTxType =
  | 'SIGNUP_BONUS'
  | 'HOLD'
  | 'RELEASE'
  | 'CREDIT'
  | 'DEBIT'
  | 'REFERRAL_REWARD' // D-132
  | 'REFERRAL_CLAWBACK' // D-132
  | 'PROMO'; // D-151

export interface Balance {
  balance: number; // = available (Sprint 1 contract, used by Profile)
  available: number; // spendable now
  held: number; // frozen by a live deal — AGREED/GIVER_CONFIRMED (D-18)
  committed: number; // D-97: занято живыми заявками (холда ещё нет, но request-гард резервирует)
}

export interface PointsTransaction {
  id: number;
  type: PointsTxType;
  amount: number; // signed; SIGNUP_BONUS/RELEASE/CREDIT > 0, HOLD < 0
  related_item_id: number | null;
  related_interest_id: number | null;
  created_at: string; // ISO 8601, UTC
}
