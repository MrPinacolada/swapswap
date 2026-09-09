/** Соцсети SWAPSWAP — общий список для футера и шапки.
 *
 * Логотипы: owner 2026-08-27 («ссылки малозаметны — добавить логотипы») пере-решил прежнее
 * «текстом, без логотипов». Ссылки без utm/igsh-хвостов — те приходят из QR-шаринга, живут
 * недолго и в постоянной ссылке только мусор.
 *
 * `hideOnAds` (прятать Instagram на рекламных роутах) убран owner'ом 2026-08-27 — вместо
 * скрытия ссылка помечается звёздочкой, сноска расшифровывается в футере.
 */
export interface SocialLink {
  id: 'tg' | 'vk' | 'ig'
  label: string
  url: string
  /** Значок сноски после подписи (расшифровка — в футере). */
  mark?: string
}

export const SOCIALS: SocialLink[] = [
  { id: 'tg', label: 'Telegram', url: 'https://t.me/swapswap_app', mark: '*' },
  { id: 'vk', label: 'ВКонтакте', url: 'https://vk.ru/swapswap_app' },
  { id: 'ig', label: 'Instagram', url: 'https://www.instagram.com/swapswap_app', mark: '**' },
]

/** Расшифровки звёздочек — рендерятся в футере под соцсетями. */
export const SOCIAL_FOOTNOTES: string[] = [
  '* Официальный канал SWAPSWAP в Telegram.',
  '** Instagram принадлежит Meta Platforms Inc. - организация признана экстремистской, её деятельность запрещена на территории РФ.',
]
