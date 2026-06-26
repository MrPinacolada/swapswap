/** Mirrors backend schemas/points.py + models/enums.py (D-07 signs). */
export type PointsTxType = 'SIGNUP_BONUS' | 'HOLD' | 'RELEASE' | 'CREDIT' | 'DEBIT';

export interface Balance {
  balance: number;
}

export interface PointsTransaction {
  id: number;
  type: PointsTxType;
  amount: number; // signed; SIGNUP_BONUS/RELEASE/CREDIT > 0, HOLD < 0
  related_item_id: number | null;
  related_interest_id: number | null;
  created_at: string; // ISO 8601, UTC
}
