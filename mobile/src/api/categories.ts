import type { Category } from '../types/category';
import { api } from './client';

export function getCategories(): Promise<Category[]> {
  return api<Category[]>('/categories');
}
