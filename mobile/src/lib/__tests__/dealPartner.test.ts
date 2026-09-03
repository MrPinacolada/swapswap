/**
 * `GET /deals/{id}/partner` спрашиваем только там, где сервер его отдаёт.
 *
 * ПОЧЕМУ ЭТО ТЕСТ, А НЕ КОММЕНТАРИЙ. 404 здесь — не сбой, а контракт: в REQUESTED стороны
 * знакомить рано, в CANCELLED уже незачем (`deal_service._PARTNER_VISIBLE_STATUSES`). Клиент же
 * ходил за профилем всегда — 14 гарантированных 404 за 31.08–03.09 в проде. Само по себе это
 * стоило лишнего круга по сети на каждое открытие отменённой сделки из истории; дороже другое —
 * такой фон в логе делает 404 обычным шумом, и настоящий, из-за которого ручка сломалась бы,
 * прочитать уже нельзя.
 *
 * Экран при этом обязан выглядеть так же, как выглядел: `partner === null` рисует в шапке
 * «Сделка», всё остальное — под `partner?.`, и запрос мы просто не делаем.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import type { DealStatus } from '../../types/deal';
import { dealExposesPartner } from '../deal';

const ALL_STATUSES: DealStatus[] = [
  'REQUESTED',
  'AGREED',
  'GIVER_CONFIRMED',
  'DISPUTED',
  'COMPLETED',
  'CANCELLED',
];

const src = (rel: string): string => {
  // Промах по пути (файл переименовали/убрали) обязан упасть, а не тихо пройти пустой строкой.
  return readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
};

describe('dealExposesPartner', () => {
  it('повторяет серверный _PARTNER_VISIBLE_STATUSES целиком', () => {
    const exposing = ALL_STATUSES.filter(dealExposesPartner);
    // Ровно те четыре, что перечислены в `backend/app/services/deal_service.py`. Список
    // литеральный намеренно: производный от самой функции он проверял бы её саму собой.
    expect(exposing).toEqual(['AGREED', 'GIVER_CONFIRMED', 'DISPUTED', 'COMPLETED']);
  });

  it('молчит в двух статусах, где ручка отвечает 404 по контракту', () => {
    expect(dealExposesPartner('REQUESTED')).toBe(false);
    expect(dealExposesPartner('CANCELLED')).toBe(false);
  });
});

describe('DealChatScreen', () => {
  // Этот jest компонентов не рендерит (см. `jest.config.js`), поэтому сам гейт заперт по
  // исходнику: без него правка сводится к комментарию, который следующий рефакторинг снимет.
  const screen = src('src/screens/deal/DealChatScreen.tsx');

  it('не зовёт getDealPartner в статусах без профиля', () => {
    expect(screen).toContain('dealExposesPartner(deal.status)');
    expect(screen).toMatch(/if \(!partnerVisible\) return;[\s\S]{0,200}getDealPartner\(deal\.id\)/);
  });

  it('оставляет запасной путь на отказ — партнёра может не быть и в «правильном» статусе', () => {
    // Удалённый аккаунт, гонка «статус уехал, пока летел запрос», просто нет сети: шапка обязана
    // пережить это, а не остаться с чужим именем.
    expect(screen).toMatch(
      /getDealPartner\(deal\.id\)[\s\S]{0,160}catch\(\(\) => alive && setPartner\(null\)\)/,
    );
  });
});
