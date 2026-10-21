/**
 * Строки экрана «Что учитываю в образах» (волна 3, `14-wave3-spec.md` 4.4): собраны из ответа
 * `GET /style/explain`, без своих знаний о подборе.
 */
import type { StyleExplain } from '../types/style';
import { pluralRu } from './format';

/** «Мини, принты. Стразы узнаю не всегда»: что распознаётся по признаку вещи — уверенно, что по
 *  словам в названии — с оговоркой (честно про то, что фильтр не всегда сработает). */
export function avoidLine(chips: StyleExplain['avoid']): string {
  const sure = chips.filter((c) => c.detect === 'attr').map((c) => c.label.toLowerCase());
  const soft = chips.filter((c) => c.detect === 'stem').map((c) => c.label.toLowerCase());
  const parts: string[] = [];
  if (sure.length) parts.push(sure.join(', '));
  if (soft.length) parts.push(`${soft.join(', ')} узнаю не всегда`);
  // Каждое предложение — с заглавной: «Мини, принты. Стразы узнаю не всегда».
  return parts.map((p) => p.charAt(0).toUpperCase() + p.slice(1)).join('. ');
}

/** «9 вещей, размер 44, твоё фото». */
export function fitLine(e: Pick<StyleExplain, 'own_items' | 'size' | 'has_photo'>): string {
  const parts = [`${e.own_items} ${pluralRu(e.own_items, 'вещь', 'вещи', 'вещей')}`];
  if (e.size) parts.push(`размер ${e.size}`);
  parts.push(e.has_photo ? 'твоё фото' : 'готовая фигура');
  return parts.join(', ');
}
