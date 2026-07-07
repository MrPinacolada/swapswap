import type { CategoryCatalog } from '../types/category';
import { api } from './client';

/** D-44: returns the grouped catalog ({ groups, categories }) for the picker. */
export function getCategories(): Promise<CategoryCatalog> {
  return api<CategoryCatalog>('/categories');
}
