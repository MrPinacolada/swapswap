import { api } from './client'
import type { SeedAccountItem, SeedTokenOut } from '../types'

/** D-86: посевные («сервисные») аккаунты — от их имени владелец публикует вещи, собранные на
 *  выездном расхламлении. Флаг виден пользователю: в приложении такой профиль помечен. */
export function listSeedAccounts(): Promise<SeedAccountItem[]> {
  return api<SeedAccountItem[]>('/admin/seed-accounts')
}

/** Слаг уходит в служебный «телефон» `seed:{slug}` и потому неизменяем после создания.
 *  Имя, био, аватар и точку на карте правят уже ОТ ИМЕНИ аккаунта — обычными ручками
 *  приложения, чтобы поведение совпадало с тем, что видит человек с телефона. */
export function createSeedAccount(body: {
  slug: string
  name: string
  city: string
  bio?: string
}): Promise<SeedAccountItem> {
  return api<SeedAccountItem>('/admin/seed-accounts', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/** Пауза не трогает опубликованные вещи и живые сделки — они донашиваются штатно. */
export function setSeedAccountPaused(id: number, paused: boolean): Promise<SeedAccountItem> {
  return api<SeedAccountItem>(`/admin/seed-accounts/${id}/${paused ? 'pause' : 'resume'}`, {
    method: 'POST',
  })
}

/** Удаление необратимо и отдаёт 409, если по аккаунту идёт живая сделка. */
export function deleteSeedAccount(id: number): Promise<unknown> {
  return api(`/admin/seed-accounts/${id}`, { method: 'DELETE' })
}

/** Доступ к аккаунту на час. Живой токен ровно один: новая выдача убивает предыдущую. */
export function issueSeedToken(id: number): Promise<SeedTokenOut> {
  return api<SeedTokenOut>(`/admin/seed-accounts/${id}/token`, { method: 'POST' })
}
