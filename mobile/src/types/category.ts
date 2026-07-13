/** Mirrors backend schemas/category.py (D-44: atomic categories + type-groups, ×3 price scale). */
export type SizeScale = 'APPAREL' | 'SHOE' | 'KIDS_HEIGHT' | 'KIDS_SHOE'; // D-52

export interface Category {
  id: number;
  key: string;
  name: string;
  group_key: string;
  base_price_points: number;
  sort_order: number;
  size_scale: SizeScale | null; // D-52: which size chips this atomic uses (null = no size step)
}

export interface CategoryGroup {
  key: string;
  name: string; // RU section header for the picker
}

/** D-52: one size chip — `code` is the ItemSize value sent back, `label` the RU display. */
export interface SizeOption {
  code: string;
  label: string;
}

/** GET /categories — grouped catalog for the searchable sectioned picker. */
export interface CategoryCatalog {
  groups: CategoryGroup[];
  categories: Category[];
  size_scales: Record<string, SizeOption[]>; // D-52: scale → ordered chips (mobile never hardcodes)
}
