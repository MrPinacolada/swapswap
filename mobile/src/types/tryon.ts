/** Mirrors backend schemas/tryon.py: TryOnOut (B-13/D-37). */
export interface TryOnResult {
  /** Presigned URL of the generated image (the garment composited on the user's photo). */
  result_url: string;
  /** Remaining try-ons in today's per-user cost-guard window. */
  remaining_today: number;
}
