/**
 * Реестр занятости полноэкранного места.
 *
 * ЗАЧЕМ ТЕСТ. Две модалки стопкой — это не «показали дважды», а сломанный экран: верхняя
 * перехватывает тапы, нижняя молча остаётся под ней. У анонса образа дня (D-125) показ вдобавок
 * разовый на всю жизнь аккаунта — сгоревший под чужой модалкой второй раз не придёт. При этом сам
 * реестр ничего не рендерит, так что съехавшее условие не проявит себя ни визуально, ни падением:
 * оно проявится редкой гонкой у живого человека.
 *
 * Отдельно заперты два флага «запрос в полёте» (`overlayPending`, `checking`) — они существуют
 * только ради этого файла, и без теста их легко принять за лишние и выкинуть.
 */
const pending: Array<(v: unknown[]) => void> = [];
jest.mock('../../api/events', () => ({
  getActiveEvents: () => new Promise((resolve) => pending.push(resolve)),
}));

jest.mock('../../api/wardrobe', () => ({
  getDailySlate: jest.fn(() => Promise.resolve({ looks: [], reveal: false, date: '2026-08-27' })),
  markDailyLookRevealed: jest.fn(() => Promise.resolve()),
}));

jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: { getItem: jest.fn(() => Promise.resolve(null)), setItem: jest.fn() },
}));

import { useDailyReveal } from '../dailyReveal';
import { useDeepLinkHold } from '../deepLinkHold';
import { useEvents } from '../events';
import { fullScreenBusy, holdReload, holdReloadOverlay, onFullScreenFree, reloadBusy } from '../fullScreen';
import { useItemSent } from '../itemSent';
import { useReferralPrompt } from '../referralPrompt';
import { useSignatureMoment } from '../signatureMoment';

beforeEach(() => {
  pending.length = 0;
  useEvents.setState({ active: [], current: null, queue: [], overlayPending: false });
  useDailyReveal.setState({ card: null, checking: false });
  useSignatureMoment.setState({ current: null, queue: [] });
  useItemSent.setState({ card: null });
  useReferralPrompt.setState({ invite: null });
  useDeepLinkHold.setState({ replaying: false, lookOnTop: false });
});

describe('fullScreenBusy', () => {
  it('никого нет — место свободно', () => {
    expect(fullScreenBusy()).toBe(false);
  });

  it('церемония на экране или в очереди — занято', () => {
    useSignatureMoment.setState({ queue: [{ kind: 'chosen' }] as never });
    expect(fullScreenBusy()).toBe(true);
  });

  it('благодарность за отданную вещь — занято', () => {
    useItemSent.setState({ card: {} as never });
    expect(fullScreenBusy()).toBe(true);
  });

  it('шторка приглашения на экране — занято (D-132)', () => {
    // Её видимость специально вынесена в стор: локальный `useState` компонента реестр прочитать
    // не может, и ровно поэтому согласие на трансграничную передачу до сих пор невидимо соседям.
    useReferralPrompt.getState().show('Аня');
    expect(fullScreenBusy()).toBe(true);
    useReferralPrompt.getState().hide();
    expect(fullScreenBusy()).toBe(false);
  });

  it('образ дня ещё только запрашивается — уже занято', () => {
    // Флаг взводится до похода в сеть нарочно: иначе сосед увидел бы пустое место, показался, а
    // через триста миллисекунд карточка образа легла бы сверху.
    useDailyReveal.setState({ checking: true });
    expect(fullScreenBusy()).toBe(true);
  });

  it('анонс свопа ещё только запрашивается — уже занято', async () => {
    const p = useEvents.getState().refresh(true);
    expect(fullScreenBusy()).toBe(true);
    pending[0]?.([]);
    await p;
    expect(fullScreenBusy()).toBe(false);
  });

  it('два запроса внахлёст: первый вернулся — место всё ещё занято', async () => {
    // iOS отдаёт `inactive → active` на одной только шторке уведомлений, так что два `refresh(true)`
    // внахлёст — обычное дело. С булевым флагом вместо счётчика `finally` первого снимал занятость,
    // пока второй был в полёте.
    const p1 = useEvents.getState().refresh(true);
    const p2 = useEvents.getState().refresh(true);
    expect(fullScreenBusy()).toBe(true);

    pending[0]?.([]);
    await p1;
    expect(fullScreenBusy()).toBe(true);

    pending[1]?.([]);
    await p2;
    expect(fullScreenBusy()).toBe(false);
  });
});

describe('reloadBusy — второй ярус, «можно ли убить рантайм»', () => {
  it('свободно — значит, скачанное обновление можно применить', () => {
    expect(reloadBusy()).toBe(false);
  });

  it('чужой полноэкранный занимает и его: перезагружаться поверх церемонии нельзя', () => {
    useItemSent.setState({ card: {} as never });
    expect(reloadBusy()).toBe(true);
  });

  it('метка держит перезагрузку, но НЕ занимает полноэкранное место', () => {
    // Разница принципиальная: недописанное сообщение в чате никакой модалки не занимает, и если
    // бы оно попадало в `fullScreenBusy`, у людей с непустым полем ввода молча перестали бы
    // показываться анонс свопа, праймер уведомлений и разовый анонс образа дня.
    const release = holdReload('chat-draft');
    expect(reloadBusy()).toBe(true);
    expect(fullScreenBusy()).toBe(false);
    release();
    expect(reloadBusy()).toBe(false);
  });

  it('одну метку держат двое — снятие первым не освобождает', () => {
    // Два аплоада, две открытые формы: булев флаг вместо счётчика снял бы занятость на первом же
    // завершении, пока второй ещё летит.
    const a = holdReload('item-form');
    const b = holdReload('item-form');
    a();
    expect(reloadBusy()).toBe(true);
    b();
    expect(reloadBusy()).toBe(false);
  });

  it('снятие идемпотентно — двойной вызов не уводит счётчик в минус', () => {
    // Цена ошибки несимметрична: лишний плюс — пропущенное обновление, лишний минус — «свободно»
    // навсегда, то есть перезагрузка поверх чужого черновика.
    const release = holdReload('tryon');
    release();
    release();
    const other = holdReload('tryon');
    expect(reloadBusy()).toBe(true);
    other();
    expect(reloadBusy()).toBe(false);
  });

  it('оверлей автообновления — шестой полноэкранный, а не просто метка', () => {
    const release = holdReloadOverlay();
    expect(fullScreenBusy()).toBe(true);
    expect(reloadBusy()).toBe(true);
    release();
    expect(fullScreenBusy()).toBe(false);
  });
});

describe('образ из ссылки канала (D-175)', () => {
  it('ссылка вот-вот откроется — место занято, и автообновление тоже ждёт', () => {
    useDeepLinkHold.setState({ replaying: true });
    expect(fullScreenBusy()).toBe(true);
    expect(reloadBusy()).toBe(true);
  });

  it('образ наверху — занято; ушла с него — ждущий хост просыпается', () => {
    useDeepLinkHold.setState({ lookOnTop: true });
    const cb = jest.fn();
    onFullScreenFree(cb);
    expect(fullScreenBusy()).toBe(true);
    // Передача эстафеты: повтор открыл образ и снял `replaying` — место всё ещё занято.
    useDeepLinkHold.setState({ replaying: false });
    expect(cb).not.toHaveBeenCalled();
    useDeepLinkHold.setState({ lookOnTop: false });
    expect(fullScreenBusy()).toBe(false);
    expect(cb).toHaveBeenCalledTimes(1);
  });
});

describe('onFullScreenFree', () => {
  it('место освободилось — зовёт один раз и отписывается', () => {
    useDailyReveal.setState({ checking: true });
    const cb = jest.fn();
    onFullScreenFree(cb);
    expect(cb).not.toHaveBeenCalled();

    useDailyReveal.setState({ checking: false });
    expect(cb).toHaveBeenCalledTimes(1);

    // Дальнейшая возня соседей уже не наша: подписка снята.
    useItemSent.setState({ card: {} as never });
    useItemSent.setState({ card: null });
    expect(cb).toHaveBeenCalledTimes(1);
  });

  it('освободил один сосед, а занят был другой — молчим, пока занято', () => {
    useDailyReveal.setState({ checking: true });
    useItemSent.setState({ card: {} as never });
    const cb = jest.fn();
    onFullScreenFree(cb);

    useItemSent.setState({ card: null });
    expect(cb).not.toHaveBeenCalled(); // образ дня всё ещё запрашивается

    useDailyReveal.setState({ checking: false });
    expect(cb).toHaveBeenCalledTimes(1);
  });

  it('закрылась шторка приглашения — место освободилось, ждущий просыпается', () => {
    useReferralPrompt.getState().show('Аня');
    const cb = jest.fn();
    onFullScreenFree(cb);
    expect(cb).not.toHaveBeenCalled();

    useReferralPrompt.getState().hide();
    expect(cb).toHaveBeenCalledTimes(1);
  });

  it('место свободно прямо сейчас — ждать нечего, колбэк не зовём', () => {
    const cb = jest.fn();
    onFullScreenFree(cb);
    useItemSent.setState({ card: {} as never });
    useItemSent.setState({ card: null });
    expect(cb).not.toHaveBeenCalled();
  });

  it('оверлей автообновления погас — ждущий просыпается', () => {
    // Отказ `reloadAsync` — единственный случай, когда оверлей уходит, не забрав с собой рантайм.
    // Без подписки на реестр меток разовый показ соседа висел бы в ожидании до чужого изменения.
    const release = holdReloadOverlay();
    const cb = jest.fn();
    onFullScreenFree(cb);
    expect(cb).not.toHaveBeenCalled();

    release();
    expect(cb).toHaveBeenCalledTimes(1);
  });

  it('отписка снимает ожидание', () => {
    useDailyReveal.setState({ checking: true });
    const cb = jest.fn();
    const stop = onFullScreenFree(cb);
    stop();
    useDailyReveal.setState({ checking: false });
    expect(cb).not.toHaveBeenCalled();
  });
});
