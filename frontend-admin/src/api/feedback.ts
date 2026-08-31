import { api } from './client'
import type {
  AdminFeedbackItem,
  AdminFeedbackReply,
  FeedbackKind,
  FeedbackStatus,
} from '../types'

/** D-72: очередь обратной связи. Без status → открытые (NEW+SEEN); newest-first. */
export function listFeedback(
  opts: { status?: FeedbackStatus; kind?: FeedbackKind } = {},
): Promise<AdminFeedbackItem[]> {
  const p = new URLSearchParams({ limit: '50' })
  if (opts.status) p.set('status', opts.status)
  if (opts.kind) p.set('kind', opts.kind)
  return api<AdminFeedbackItem[]>(`/admin/feedback?${p.toString()}`)
}

/** D-72: двигаем статус ВПЕРЁД (NEW → SEEN → DONE); назад/повтор → 409 invalid_transition. */
export function setFeedbackStatus(id: number, status: FeedbackStatus): Promise<unknown> {
  return api(`/admin/feedback/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}

/** Максимум ответа — как у самого обращения (backend/app/schemas/feedback.py). */
export const REPLY_MAX = 2000

/** D-72: ответ модератора на обращение.
 *  Статусом управляет бэк: обращение в NEW само уходит в SEEN, закрытое остаётся закрытым —
 *  отдельно жать «В работу» не нужно, и ответить на закрытое можно.
 *
 *  Возвращаем созданный ответ, только если бэк отдал его целиком; иначе null, и страница
 *  перечитывает список. Рядом в этом же контракте создание обращения отвечает голым `{id}`,
 *  так что закладываться на полный объект нельзя.
 *
 *  `status` — статус ОБРАЩЕНИЯ после вставки (D-128): бэк сам двигает NEW → SEEN, и это
 *  единственное поле, которое страница не может вывести сама, не повторяя его логику. */
export async function replyFeedback(
  id: number,
  text: string,
): Promise<(AdminFeedbackReply & { status?: FeedbackStatus }) | null> {
  const res = await api<(Partial<AdminFeedbackReply> & { status?: FeedbackStatus }) | null>(
    `/admin/feedback/${id}/reply`,
    {
      method: 'POST',
      body: JSON.stringify({ text }),
    },
  )
  if (!res || typeof res.id !== 'number' || typeof res.text !== 'string') return null
  if (typeof res.created_at !== 'string') return null
  return {
    id: res.id,
    author_id: res.author_id ?? null,
    author_name: res.author_name ?? null,
    text: res.text,
    created_at: res.created_at,
    status: res.status,
  }
}
