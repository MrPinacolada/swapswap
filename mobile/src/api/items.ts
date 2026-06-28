import type { FeedItem, Item, ItemCondition } from '../types/item';
import { api, apiForm } from './client';

export interface PhotoFile {
  uri: string;
  name: string;
  type: string;
}

export function getFeed(cursor?: number, limit = 20): Promise<FeedItem[]> {
  let path = `/items/feed?limit=${limit}`;
  if (cursor != null) path += `&cursor=${cursor}`;
  return api<FeedItem[]>(path);
}

export function getMyItems(): Promise<Item[]> {
  return api<Item[]>('/items/mine');
}

export function getItem(id: number): Promise<Item> {
  return api<Item>(`/items/${id}`);
}

export interface CreateItemInput {
  categoryId: number;
  title: string;
  description?: string;
  district?: string;
  declaredCondition: ItemCondition; // B-05: user-declared, neuro verifies
  conditionNote?: string; // B-05: optional «что стоит знать» (≤80)
  photos: PhotoFile[];
}

function appendPhotos(form: FormData, photos: PhotoFile[]): void {
  for (const p of photos) {
    // RN FormData accepts a {uri,name,type} file object; TS only knows Blob.
    form.append('photos', { uri: p.uri, name: p.name, type: p.type } as unknown as Blob);
  }
}

export function createItem(input: CreateItemInput): Promise<Item> {
  const form = new FormData();
  form.append('category_id', String(input.categoryId));
  form.append('title', input.title);
  form.append('declared_condition', input.declaredCondition);
  if (input.description) form.append('description', input.description);
  if (input.conditionNote) form.append('condition_note', input.conditionNote);
  if (input.district) form.append('district', input.district);
  appendPhotos(form, input.photos);
  return apiForm<Item>('/items', form);
}

export function resubmitItem(id: number, photos: PhotoFile[]): Promise<Item> {
  const form = new FormData();
  appendPhotos(form, photos);
  return apiForm<Item>(`/items/${id}/resubmit`, form);
}
