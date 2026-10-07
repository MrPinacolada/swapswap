import { create } from 'zustand';

/**
 * Образ из ссылки канала держит полноэкранное место (D-175, tg-autopost §6.2). Пишет только
 * `lib/deepLinkRuntime.ts`, читает только `store/fullScreen.ts`; решения — чистыми функциями в
 * `lib/deepLink.ts` (`replayHoldsFullScreen`, `deepLinkLookOnTop`), там же и почему.
 *
 * Стор, а не модульные переменные, ради `onFullScreenFree`: ждущий хост должен проснуться в тот
 * же миг, когда человек ушёл с образа, а будит его именно подписка на стор.
 */
interface DeepLinkHoldState {
  /** Проход повтора вот-вот откроет образ (отложенная ссылка или запасной показ, сеть в полёте). */
  replaying: boolean;
  /** Экран образа из ссылки — верхний маршрут корневого стека. */
  lookOnTop: boolean;
}

export const useDeepLinkHold = create<DeepLinkHoldState>(() => ({
  replaying: false,
  lookOnTop: false,
}));
