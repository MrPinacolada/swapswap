/**
 * S-LOG (план ленты 25.09): довесок к решению по карточке Shop. Контракт общий с бэком: имена и
 * границы — как у свайпа Даром (`api/swipes.SwipeSignals`, серверная `SwipeSignalIn`), плюс
 * `explore`. Клэмпы дублируют серверные по той же причине, что в Даром (`lib/feedSignals`):
 * слать заведомый мусор — кормить анти-фрод собственными артефактами.
 *
 * Чистый модуль (тип из `api/shop` стирается при сборке): заперт `lib/__tests__/shopSignals.test.ts`.
 */
import type { ShopDecisionSignals } from '../api/shop';
import {
  clampSignal,
  DWELL_MS_MAX,
  PHOTO_VIEWS_MAX,
  POSITION_MAX,
  SESSION_SEQ_MAX,
} from './feedSignals';

export interface ShopCollectedSignals {
  dwellMs: number;
  photoViews: number;
  zoomed: boolean;
  /** Волна C: открывала экран товара с этой карточки (дольше `SHOP_INFO_OPENED_MIN_MS`). */
  infoOpened: boolean;
}

export function shopDecisionSignals(input: {
  interactionId: string;
  /** Собранное декой по карточке; `null` — запись потерялась (гонка ремоунта). */
  collected: ShopCollectedSignals | null;
  /** Индекс карточки внутри своей страницы `/shop/feed` на момент фетча (§12.1), если известен. */
  position: number | undefined;
  sessionSeq: number;
  /** Флаг ε-пина с карточки; нет поля — ключа в решении тоже нет. */
  explore: boolean | undefined;
  /** Поиск (02.10): признаки, зафиксированные активным запросом (`lib/shopSearch.fixedFeatures`).
   *  Пусто или нет — ключа нет: решение без запроса кредитует профиль как раньше. */
  fixed?: readonly string[];
}): ShopDecisionSignals {
  const { collected } = input;
  return {
    interaction_id: input.interactionId,
    dwell_ms: collected ? clampSignal(collected.dwellMs, DWELL_MS_MAX) : null,
    photo_views: collected ? clampSignal(collected.photoViews, PHOTO_VIEWS_MAX) : null,
    zoomed: collected ? collected.zoomed : null,
    info_opened: collected ? collected.infoOpened : null,
    position: clampSignal(input.position ?? NaN, POSITION_MAX),
    session_seq: clampSignal(input.sessionSeq, SESSION_SEQ_MAX),
    ...(input.explore === undefined ? {} : { explore: input.explore }),
    ...(input.fixed && input.fixed.length > 0 ? { fixed: [...input.fixed] } : {}),
  };
}
