/**
 * Связка стора позиции ленты с сервером (спек 08-ui-final §1.5, `GET/PUT /users/me/feed-position`).
 *
 * Почему отдельный модуль. `store/feedMode` не может импортировать `api/users` (его читают
 * тесты чистых функций без RN, а API-клиент тянет AppState), а `store/profile` не может
 * импортировать `feedMode` (тот читает AsyncStorage на загрузке модуля, чего в тестах профиля
 * нет). Оба стора существуют независимо, а мостик ставится один раз из App.tsx, только под
 * флагом: с выключенным `SHOP_FEED` ничего не подписывается и не пишется.
 *
 * Правило источника правды: локальное значение до ответа и после него. Сервер перекрывает
 * только диск и только пока человек не переключал ленту сам в этой сессии; PUT уходит
 * fire-and-forget и на отказ не откатывает (следующий `/users/me` привезёт то, что записалось).
 */
import { putFeedPosition } from '../api/users';
import { SHOP_FEED } from '../lib/shopFeed';
import { applyServerFeedPosition, installFeedPositionWriter } from './feedMode';
import { useProfile } from './profile';
import { useShop } from './shop';

let installed = false;

export function installFeedPositionSync(): void {
  if (!SHOP_FEED || installed) return;
  installed = true;
  installFeedPositionWriter((position) => {
    void putFeedPosition(position).catch(() => undefined);
  });
  // Профиль перечитывается на каждом старте и фокусе; переносим только реальную смену ответа,
  // а «не трогали ли ленту в этой сессии» решает сам стор.
  applyServerFeedPosition(useProfile.getState().serverFeedPosition);
  useProfile.subscribe((state, prev) => {
    if (state.serverFeedPosition !== prev.serverFeedPosition) {
      applyServerFeedPosition(state.serverFeedPosition);
    }
    // Счётчик на сердце (D-0.21) — один раз на вход в аккаунт; дальше его двигают свайпы и
    // вход на вкладку, а лента Shop сама перечитывает его на возвращении из фона.
    if (state.loaded && state.userId != null && state.userId !== prev.userId) {
      void useShop.getState().refreshUnseen();
    }
  });
}
