/** Mirrors backend schemas/category.py (D-44: atomic categories + type-groups, ×3 price scale). */
export interface Category {
  id: number;
  key: string;
  name: string;
  group_key: string;
  base_price_points: number;
  sort_order: number;
}

export interface CategoryGroup {
  key: string;
  name: string; // RU section header for the picker
}

/** GET /categories — grouped catalog for the searchable sectioned picker. */
export interface CategoryCatalog {
  groups: CategoryGroup[];
  categories: Category[];
}
