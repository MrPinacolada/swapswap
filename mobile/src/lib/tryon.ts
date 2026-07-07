/** D-46: the swipe-card try-on icon appears only on fit-relevant type-groups — clothing you'd
 * actually want to see on yourself. Footwear/bags/accessories are excluded (no meaningful try-on,
 * and the UX gate warned against cluttering the card where the value is zero). Mirrors the
 * fit-buckets of the backend `fashn_category` map. */
const FIT_GROUPS = new Set(['TOPS', 'BOTTOMS', 'DRESSES', 'OUTERWEAR', 'SWIMWEAR']);

export function canTryOnGroup(groupKey: string | null): boolean {
  return groupKey != null && FIT_GROUPS.has(groupKey);
}
