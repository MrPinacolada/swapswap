/**
 * Корешок «Хочу забрать» после свайпа вправо: переходы, таймеры, свободные баллы, подавление
 * после трёх закрытий, разбор ошибок сервера (с `details` нового бэка и без него) и замок на
 * запрещённые слова во всей таблице копии.
 *
 * Логика вынесена из компонента ровно затем, чтобы её можно было прогнать без рендера: цена
 * ошибки здесь — либо заявка, которой человек не делал (воскресший корешок), либо обещание
 * «вещь в избранном», которое сервер не подтвердил.
 */
import {
  CLAIM_COPY,
  CLAIM_FIT_SLACK,
  CLAIM_IDLE,
  CLAIM_MS,
  CLAIM_SUPPRESS_AFTER,
  canAfford,
  claimA11yShown,
  claimActionsFit,
  claimAllCopy,
  claimDismissalCounts,
  claimExitMs,
  claimFailureEvent,
  claimIgnored,
  claimInsufficientLine,
  claimLifetimeMs,
  claimReduce,
  claimShowDelayMs,
  claimTitle,
  freePoints,
  insufficientFromDetails,
  isClaimSuppressed,
  mapClaimError,
  mapWithdrawError,
  noteClaimDismissed,
  noteClaimSucceeded,
  parseInsufficientMessage,
  resetClaimSession,
  type ClaimItem,
  type ClaimLive,
  type ClaimState,
} from '../claimStub';

const item: ClaimItem = {
  id: 7,
  title: 'Куртка Zara',
  size: 'APPAREL_44',
  price: 12,
  photo: 'https://s3/photo.jpg',
  blurhash: null,
};

function offer(over: Partial<{ free: number | null; committed: number; first: boolean }> = {}): ClaimState {
  return claimReduce(CLAIM_IDLE, {
    type: 'offer',
    item,
    first: over.first ?? false,
    free: over.free === undefined ? 15 : over.free,
    committed: over.committed ?? 0,
    now: 1000,
  });
}

function live(s: ClaimState): ClaimLive {
  if (s.phase === 'idle') throw new Error('ожидалось живое состояние');
  return s;
}

const apiErr = (
  code: string,
  status: number,
  message = '',
  details?: Record<string, unknown> | null,
) => ({ code, status, message, details });

// ── Переходы ──────────────────────────────────────────────────────────────────────────────────

describe('переходы', () => {
  it('предложение → тап → отправлена → отмена → отменено', () => {
    let s = offer();
    expect(s.phase).toBe('offer');
    s = claimReduce(s, { type: 'tap' });
    expect(s.phase).toBe('sending');
    s = claimReduce(s, { type: 'sent', dealId: 42 });
    expect(s.phase).toBe('sent');
    expect(live(s).dealId).toBe(42);
    s = claimReduce(s, { type: 'cancel' });
    expect(s.phase).toBe('cancelling');
    s = claimReduce(s, { type: 'cancelled', refavorited: true });
    expect(s.phase).toBe('cancelled');
    expect(live(s).refavorited).toBe(true);
  });

  it('тап без баллов — no-op: CTA выключена, заявка не уходит', () => {
    const s = offer({ free: 4 });
    expect(live(s).insufficient).toEqual({ needed: 12, free: 4, committed: 0 });
    expect(claimReduce(s, { type: 'tap' })).toBe(s);
  });

  it('неизвестный остаток не блокирует: сервер остаётся истиной', () => {
    const s = offer({ free: null });
    expect(live(s).insufficient).toBeNull();
    expect(claimReduce(s, { type: 'tap' }).phase).toBe('sending');
  });

  it('ответ сервера на чужое состояние не воскрешает корешок', () => {
    // Заявку заменил следующий свайп, потом пришёл ack старой — старая не должна всплыть.
    const idle = claimReduce(offer(), { type: 'dismiss', reason: 'swipe' });
    expect(claimReduce(idle, { type: 'sent', dealId: 1 })).toBe(idle);
    expect(claimReduce(idle, { type: 'failed', outcome: { phase: 'taken' } })).toBe(idle);
    // И «отправлена» не приходит в предложение, где тапа не было.
    const o = offer();
    expect(claimReduce(o, { type: 'sent', dealId: 1 })).toBe(o);
  });

  it('исходы запроса раскладываются по состояниям 4.3 / 4.7 / 4.8 / 4.9 / already_sent', () => {
    const sending = claimReduce(offer(), { type: 'tap' });
    expect(claimReduce(sending, { type: 'failed', outcome: { phase: 'taken' } }).phase).toBe('taken');
    const gone = claimReduce(sending, {
      type: 'failed',
      outcome: { phase: 'owner_gone', message: 'Хозяйка ушла.' },
    });
    expect(gone.phase).toBe('owner_gone');
    expect(live(gone).message).toBe('Хозяйка ушла.');
    const short = claimReduce(sending, {
      type: 'failed',
      outcome: { phase: 'insufficient', numbers: { needed: 12, free: 4, committed: 8 } },
    });
    expect(short.phase).toBe('insufficient');
    expect(live(short).insufficient).toEqual({ needed: 12, free: 4, committed: 8 });
    expect(
      claimReduce(sending, { type: 'failed', outcome: { phase: 'name_required' } }).phase,
    ).toBe('name_required');
    const err = claimReduce(sending, {
      type: 'failed',
      outcome: { phase: 'error', message: CLAIM_COPY.error_429 },
    });
    expect(err.phase).toBe('error');
    expect(live(err).message).toBe(CLAIM_COPY.error_429);
    const mine = claimReduce(sending, { type: 'failed', outcome: { phase: 'already_sent' } });
    expect(mine.phase).toBe('already_sent');
    expect(live(mine).dealId).toBeNull();
  });

  it('«заявка уже отправлена»: отменить нечего — id сделки неизвестен, cancel — no-op', () => {
    const mine = claimReduce(claimReduce(offer(), { type: 'tap' }), {
      type: 'failed',
      outcome: { phase: 'already_sent' },
    });
    expect(claimReduce(mine, { type: 'cancel' })).toBe(mine);
  });

  it('«Повторить» из ошибки снова отправляет', () => {
    const err = claimReduce(claimReduce(offer(), { type: 'tap' }), {
      type: 'failed',
      outcome: { phase: 'error', message: CLAIM_COPY.error_sub },
    });
    const again = claimReduce(err, { type: 'tap' });
    expect(again.phase).toBe('sending');
    expect(live(again).message).toBeNull();
  });

  it('отмена: транзиент возвращает в «отправлена», 409 — «хозяйка уже приняла» с её текстом', () => {
    const cancelling = claimReduce(
      claimReduce(claimReduce(offer(), { type: 'tap' }), { type: 'sent', dealId: 42 }),
      { type: 'cancel' },
    );
    const back = claimReduce(cancelling, { type: 'cancel_failed', late: null });
    expect(back.phase).toBe('sent');
    expect(live(back).dealId).toBe(42);
    const late = claimReduce(cancelling, { type: 'cancel_failed', late: 'Уже принято.' });
    expect(late.phase).toBe('accepted');
    expect(live(late).message).toBe('Уже принято.');
  });

  it('отмена возможна только из «отправлена» с известной сделкой', () => {
    const o = offer();
    expect(claimReduce(o, { type: 'cancel' })).toBe(o);
    const sentNoDeal: ClaimState = { ...live(o), phase: 'sent', dealId: null };
    expect(claimReduce(sentNoDeal, { type: 'cancel' })).toBe(sentNoDeal);
  });

  it('следующий правый свайп заменяет содержимое: новое предложение поверх любого состояния', () => {
    const sent = claimReduce(claimReduce(offer(), { type: 'tap' }), { type: 'sent', dealId: 1 });
    const next = claimReduce(sent, {
      type: 'offer',
      item: { ...item, id: 8, title: 'Юбка' },
      first: false,
      free: 3,
      committed: 12,
      now: 2000,
    });
    expect(next.phase).toBe('offer');
    expect(live(next).item.id).toBe(8);
    expect(live(next).dealId).toBeNull();
    expect(live(next).shownAt).toBe(2000);
  });

  it('dismiss запоминает причину (уход по свайпу короче), повторный dismiss — no-op', () => {
    const idle = claimReduce(offer(), { type: 'dismiss', reason: 'swipe' });
    expect(idle).toEqual({ phase: 'idle', reason: 'swipe' });
    expect(claimReduce(idle, { type: 'dismiss', reason: 'timeout' })).toBe(idle);
  });

  it('крестик после отправки только прячет: заявка остаётся, отмена из idle — no-op', () => {
    const sent = claimReduce(claimReduce(offer(), { type: 'tap' }), { type: 'sent', dealId: 42 });
    const idle = claimReduce(sent, { type: 'dismiss', reason: 'close' });
    expect(idle).toEqual({ phase: 'idle', reason: 'close' });
    // Withdraw возможен только из живого «отправлена» — спрятанный корешок заявку не трогает.
    expect(claimReduce(idle, { type: 'cancel' })).toBe(idle);
  });
});

// ── Таймеры ───────────────────────────────────────────────────────────────────────────────────

describe('таймеры жизни', () => {
  it('константы: 6 / 8 / 3 / 2.5 / 3 / 8 с, скринридер 15', () => {
    expect(CLAIM_MS.offer).toBe(6000);
    expect(CLAIM_MS.first).toBe(8000);
    // План звал 5 с; owner 2026-09-03: «отправлена» висит слишком долго → 3 с.
    expect(CLAIM_MS.sent).toBe(3000);
    expect(CLAIM_MS.cancelled).toBe(2500);
    expect(CLAIM_MS.taken).toBe(3000);
    expect(CLAIM_MS.error).toBe(8000);
    expect(CLAIM_MS.screenReader).toBe(15000);
  });

  it('предложение 6 с, первая заявка 8 с, нехватка 6 с', () => {
    expect(claimLifetimeMs(live(offer()))).toBe(6000);
    expect(claimLifetimeMs(live(offer({ first: true })))).toBe(8000);
    expect(claimLifetimeMs(live(offer({ free: 2 })))).toBe(6000);
  });

  it('состояния после тапа', () => {
    const base = live(offer());
    const at = (phase: ClaimLive['phase']): ClaimLive => ({ ...base, phase });
    expect(claimLifetimeMs(at('sent'))).toBe(3000);
    expect(claimLifetimeMs(at('already_sent'))).toBe(3000);
    expect(claimLifetimeMs(at('cancelled'))).toBe(2500);
    expect(claimLifetimeMs(at('taken'))).toBe(3000);
    expect(claimLifetimeMs(at('owner_gone'))).toBe(3000);
    expect(claimLifetimeMs(at('accepted'))).toBe(3000);
    expect(claimLifetimeMs(at('error'))).toBe(8000);
    expect(claimLifetimeMs(at('insufficient'))).toBe(6000);
  });

  it('запрос в полёте и «Сначала имя» не гаснут сами', () => {
    const base = live(offer());
    expect(claimLifetimeMs({ ...base, phase: 'sending' })).toBeNull();
    expect(claimLifetimeMs({ ...base, phase: 'cancelling' })).toBeNull();
    expect(claimLifetimeMs({ ...base, phase: 'name_required' })).toBeNull();
  });

  it('со скринридером любой таймер — 15 с, а бестаймерные так и остаются без таймера', () => {
    const base = live(offer());
    expect(claimLifetimeMs(base, true)).toBe(15000);
    expect(claimLifetimeMs({ ...base, phase: 'cancelled' }, true)).toBe(15000);
    expect(claimLifetimeMs({ ...base, phase: 'name_required' }, true)).toBeNull();
  });

  it('показ не раньше конца полёта + 120 мс и не позже 4 с после свайпа', () => {
    expect(CLAIM_MS.flingSettle).toBe(350);
    expect(claimShowDelayMs(1000, 1100)).toBe(250); // ack быстрый — ждём хвост полёта
    expect(claimShowDelayMs(1000, 1350)).toBe(0);
    expect(claimShowDelayMs(1000, 2000)).toBe(0); // ack после полёта — сразу
    expect(claimShowDelayMs(1000, 5000)).toBe(0); // ровно 4 с — ещё показываем
    expect(claimShowDelayMs(1000, 5001)).toBeNull(); // позже — пропускаем
  });

  it('уход по свайпу короче ухода по таймеру, чтобы не спорить с полётом карточки', () => {
    expect(CLAIM_MS.exitSwipe).toBeLessThan(CLAIM_MS.exit);
    expect(CLAIM_MS.exit).toBe(180);
    expect(CLAIM_MS.enter).toBe(320);
  });

  it('длительность ухода по причине: только свайп короткий, крестик — как таймер и «Оставить»', () => {
    expect(claimExitMs('swipe')).toBe(CLAIM_MS.exitSwipe);
    for (const reason of ['timeout', 'keep', 'close', 'nav', 'reset'] as const) {
      expect(claimExitMs(reason)).toBe(CLAIM_MS.exit);
    }
    expect(claimExitMs(null)).toBe(CLAIM_MS.exit);
  });
});

// ── Баллы ─────────────────────────────────────────────────────────────────────────────────────

describe('свободные баллы (D-97)', () => {
  it('available − committed, клэмп в ноль, null пока стор пуст', () => {
    expect(freePoints(15, 0)).toBe(15);
    expect(freePoints(15, 11)).toBe(4);
    expect(freePoints(3, 12)).toBe(0); // перекоммит / админ-DEBIT: не «у тебя −9»
    expect(freePoints(null, 5)).toBeNull();
  });

  it('canAfford: хватает при равенстве, неизвестный остаток не мешает', () => {
    expect(canAfford(12, 12)).toBe(true);
    expect(canAfford(12, 11)).toBe(false);
    expect(canAfford(12, null)).toBe(true);
  });

  it('предложение с нехваткой несёт числа для строки 4.3, включая хвост про заявки', () => {
    const s = live(offer({ free: 4, committed: 8 }));
    expect(s.insufficient).toEqual({ needed: 12, free: 4, committed: 8 });
    expect(claimInsufficientLine(s.insufficient!)).toBe('нужно 12 · свободно 4 · 8 в заявках');
    expect(claimInsufficientLine({ needed: 12, free: 4, committed: 0 })).toBe(
      'нужно 12 · свободно 4',
    );
  });
});

// ── Подавление после закрытий ─────────────────────────────────────────────────────────────────

describe('подавление после трёх закрытий без заявки', () => {
  beforeEach(resetClaimSession);

  it('после трёх явных отказов корешок не показываем; успешная заявка сбрасывает счётчик', () => {
    expect(CLAIM_SUPPRESS_AFTER).toBe(3);
    const o = offer();
    // Три вида отказа — по одному каждого: крестик, «Оставить», таймаут.
    for (const reason of ['close', 'keep'] as const) {
      if (claimDismissalCounts(o, reason)) noteClaimDismissed();
    }
    expect(isClaimSuppressed()).toBe(false);
    if (claimDismissalCounts(o, 'timeout')) noteClaimDismissed();
    expect(isClaimSuppressed()).toBe(true);
    noteClaimSucceeded();
    expect(isClaimSuppressed()).toBe(false);
  });

  it('проигнорированным считается только живое предложение, на которое было чем ответить', () => {
    expect(claimIgnored(offer())).toBe(true);
    expect(claimIgnored(offer({ free: 2 }))).toBe(false); // без баллов ответить нечем
    const sending = claimReduce(offer(), { type: 'tap' });
    expect(claimIgnored(sending)).toBe(false);
    expect(claimIgnored(claimReduce(sending, { type: 'failed', outcome: { phase: 'taken' } }))).toBe(
      false,
    );
    expect(claimIgnored(CLAIM_IDLE)).toBe(false);
  });

  it('в счётчик идут только явные отказы: крестик, «Оставить», полный таймаут', () => {
    const o = offer();
    for (const reason of ['close', 'keep', 'timeout'] as const) {
      expect(claimDismissalCounts(o, reason)).toBe(true);
    }
    // Листание — не отказ: три сохранённые подряд вещи не должны выключать корешок на сессию.
    expect(claimDismissalCounts(o, 'swipe')).toBe(false);
    expect(claimDismissalCounts(o, 'nav')).toBe(false); // ушла по ссылке корешка
    expect(claimDismissalCounts(o, 'reset')).toBe(false); // сменила фильтр / нудж поверх
    // Даже явный отказ считается только от предложения, на которое было чем ответить.
    expect(claimDismissalCounts(offer({ free: 2 }), 'close')).toBe(false);
    const sent = claimReduce(claimReduce(o, { type: 'tap' }), { type: 'sent', dealId: 1 });
    expect(claimDismissalCounts(sent, 'close')).toBe(false); // спрятала «отправлена» — не игнор
  });

  it('серия правых свайпов (replaced) и левых (swipe) счётчик не двигает', () => {
    // FeedScreen на замену содержимого noteClaimDismissed не зовёт вовсе; на уход по свайпу —
    // только через claimDismissalCounts, а он для 'swipe' всегда false.
    const o = offer();
    for (let i = 0; i < 10; i += 1) {
      if (claimDismissalCounts(o, 'swipe')) noteClaimDismissed();
    }
    expect(isClaimSuppressed()).toBe(false);
  });

  it('крестик считается как «Оставить»: закрыл предложение — +1, спрятал «отправлена» — нет', () => {
    const sent = claimReduce(claimReduce(offer(), { type: 'tap' }), { type: 'sent', dealId: 1 });
    if (claimDismissalCounts(offer(), 'close')) noteClaimDismissed();
    if (claimDismissalCounts(sent, 'close')) noteClaimDismissed();
    noteClaimDismissed();
    expect(isClaimSuppressed()).toBe(false); // 2 из 3: «отправлена» не посчиталась
    noteClaimDismissed();
    expect(isClaimSuppressed()).toBe(true);
  });
});

// ── Ошибки сервера ────────────────────────────────────────────────────────────────────────────

describe('маппинг ошибок request', () => {
  const fallback = { price: 12, free: 15, committed: 0 };

  it('409 item_not_available / already_requested без details → «Уже забрали»', () => {
    expect(mapClaimError(apiErr('item_not_available', 409, 'x'), fallback)).toEqual({
      phase: 'taken',
    });
    expect(mapClaimError(apiErr('already_requested', 409, 'x'), fallback)).toEqual({
      phase: 'taken',
    });
    expect(mapClaimError(apiErr('already_requested', 409, 'x', null), fallback)).toEqual({
      phase: 'taken',
    });
    expect(mapClaimError(apiErr('already_requested', 409, 'x', { mine: false }), fallback)).toEqual(
      { phase: 'taken' },
    );
  });

  it('409 already_requested с details.mine → «заявка уже отправлена», не «уже забрали»', () => {
    expect(mapClaimError(apiErr('already_requested', 409, 'x', { mine: true }), fallback)).toEqual({
      phase: 'already_sent',
    });
    // Строка «true» — не булево: старый разбор, «уже забрали».
    expect(mapClaimError(apiErr('already_requested', 409, 'x', { mine: 'true' }), fallback)).toEqual(
      { phase: 'taken' },
    );
  });

  it('409 owner_unavailable → «Забрать не выйдет» с серверным текстом', () => {
    const msg = 'Хозяйка вещи больше не в приложении — забрать не выйдет.';
    expect(mapClaimError(apiErr('owner_unavailable', 409, msg), fallback)).toEqual({
      phase: 'owner_gone',
      message: msg,
    });
  });

  it('422 insufficient_points с details: числа оттуда, строка и стор не нужны', () => {
    const details = { need: 12, free: 4, committed: 8 };
    expect(insufficientFromDetails(details)).toEqual({ needed: 12, free: 4, committed: 8 });
    expect(insufficientFromDetails({ need: 12, free: 4 })).toEqual({ needed: 12, free: 4, committed: 0 });
    expect(insufficientFromDetails({ need: '12', free: 4 })).toBeNull(); // мусор = поля нет
    expect(insufficientFromDetails({ need: 12 })).toBeNull();
    expect(insufficientFromDetails(null)).toBeNull();
    expect(insufficientFromDetails(undefined)).toBeNull();
    // details бьёт строку: строка говорит одно, details — другое, верим структуре.
    const msg = 'Нужно 99 баллов, у тебя 1.';
    expect(mapClaimError(apiErr('insufficient_points', 422, msg, details), fallback)).toEqual({
      phase: 'insufficient',
      numbers: { needed: 12, free: 4, committed: 8 },
    });
  });

  it('422 insufficient_points без details (старый бэк): числа из строки ответа', () => {
    const withTail = 'Нужно 12 баллов, у тебя 4 свободно (8 в других заявках).';
    expect(parseInsufficientMessage(withTail)).toEqual({ needed: 12, free: 4, committed: 8 });
    expect(parseInsufficientMessage('Нужно 3 балла, у тебя 1.')).toEqual({
      needed: 3,
      free: 1,
      committed: 0,
    });
    expect(parseInsufficientMessage('что-то другое')).toBeNull();
    expect(mapClaimError(apiErr('insufficient_points', 422, withTail), fallback)).toEqual({
      phase: 'insufficient',
      numbers: { needed: 12, free: 4, committed: 8 },
    });
    // Мусорные details не мешают разбору строки.
    expect(
      mapClaimError(apiErr('insufficient_points', 422, withTail, { need: 'x' }), fallback),
    ).toEqual({ phase: 'insufficient', numbers: { needed: 12, free: 4, committed: 8 } });
  });

  it('422 insufficient_points без details и без разборной строки → числа из стора, а без стора — null', () => {
    expect(mapClaimError(apiErr('insufficient_points', 422, ''), { price: 12, free: 4, committed: 2 }))
      .toEqual({ phase: 'insufficient', numbers: { needed: 12, free: 4, committed: 2 } });
    expect(
      mapClaimError(apiErr('insufficient_points', 422, ''), { price: 12, free: null, committed: 0 }),
    ).toEqual({ phase: 'insufficient', numbers: null });
  });

  it('незнакомый 4xx-код (в т.ч. исторический request_limit) → обычное «Не отправилось» с серверным текстом', () => {
    // Потолка живых заявок нет (owner 2026-09-03): замок — баллы через гард D-97. Если старый
    // бэк всё же пришлёт код, корешок не должен ни падать, ни выдумывать особое состояние.
    const msg = 'Уже 3 заявки ждут ответа.';
    expect(
      mapClaimError(apiErr('request_limit', 422, msg, { limit: 3, live: 3 }), fallback),
    ).toEqual({ phase: 'error', message: msg });
    expect(mapClaimError(apiErr('request_limit', 422, ''), fallback)).toEqual({
      phase: 'error',
      message: CLAIM_COPY.error_sub,
    });
  });

  it('profile_name_required → «Сначала имя» по коду, каким бы ни был статус (на бэке 403)', () => {
    expect(mapClaimError(apiErr('profile_name_required', 403, 'Как тебя зовут?'), fallback)).toEqual(
      { phase: 'name_required' },
    );
    expect(mapClaimError(apiErr('profile_name_required', 422, ''), fallback)).toEqual({
      phase: 'name_required',
    });
  });

  it('429 → ошибка с копией свайпов «Слишком быстро. Секунду.»', () => {
    expect(mapClaimError(apiErr('rate_limited', 429, 'Too Many Requests'), fallback)).toEqual({
      phase: 'error',
      message: CLAIM_COPY.error_429,
    });
  });

  it('сеть, таймаут, 5xx и не-ApiClientError → «Проверь связь…»', () => {
    expect(mapClaimError(apiErr('network_error', 0, 'Нет связи.'), fallback)).toEqual({
      phase: 'error',
      message: CLAIM_COPY.error_sub,
    });
    expect(mapClaimError(apiErr('http_error', 500, 'Internal Server Error'), fallback)).toEqual({
      phase: 'error',
      message: CLAIM_COPY.error_sub,
    });
    expect(mapClaimError(new Error('boom'), fallback)).toEqual({
      phase: 'error',
      message: CLAIM_COPY.error_sub,
    });
  });

  it('прочие 4xx с телом — серверный текст (он по контракту русский и по делу)', () => {
    expect(mapClaimError(apiErr('self_request', 422, 'Нельзя забрать свою вещь.'), fallback)).toEqual(
      { phase: 'error', message: 'Нельзя забрать свою вещь.' },
    );
  });

  it('телеметрия исходов: owner_gone считается как taken; already_sent — своё', () => {
    expect(claimFailureEvent({ phase: 'taken' })).toBe('taken');
    expect(claimFailureEvent({ phase: 'owner_gone', message: '' })).toBe('taken');
    expect(claimFailureEvent({ phase: 'already_sent' })).toBe('already_sent');
    expect(claimFailureEvent({ phase: 'insufficient', numbers: null })).toBe('insufficient');
    expect(claimFailureEvent({ phase: 'name_required' })).toBe('name_required');
    expect(claimFailureEvent({ phase: 'error', message: '' })).toBe('error');
  });
});

describe('маппинг ошибок withdraw', () => {
  it('409 — хозяйка приняла: серверный текст, иначе транзиент', () => {
    expect(mapWithdrawError(apiErr('deal_not_requested', 409, 'Запрос уже принят.'))).toEqual({
      late: 'Запрос уже принят.',
    });
    expect(mapWithdrawError(apiErr('deal_not_requested', 409, ''))).toEqual({
      late: CLAIM_COPY.accepted_fallback,
    });
    expect(mapWithdrawError(apiErr('network_error', 0, 'Нет связи.'))).toEqual({ late: null });
    expect(mapWithdrawError(new Error('boom'))).toEqual({ late: null });
  });
});

// ── Ряд действий ──────────────────────────────────────────────────────────────────────────────

describe('ряд действий: ряд или столбик (claimActionsFit)', () => {
  // Замеры с симулятора (Golos, pt, внешние ширины с паддингами): CTA «Хочу забрать» ≈ 137,
  // «Оставить в избранном» ≈ 166; при системном шрифте ×1.3 — 169 / 211. Ширина ряда =
  // окно − 2×12 (дека) − 2×10 (корешок) − 2×14 (бумага): 390 → 318, 360 → 288, 320 → 248.
  const gap = 12;
  const normal = { cta: 137, gap, secondary: 166 };
  const scaled = { cta: 169, gap, secondary: 211 };

  it('окно 390: ряд; 360 (телефон владельца): столбик — не режем ни кнопку, ни фразу', () => {
    expect(claimActionsFit({ row: 318, ...normal })).toBe('row');
    expect(claimActionsFit({ row: 288, ...normal })).toBe('stack');
  });

  it('системный шрифт ×1.3: столбик уже на 390, и тем более на 360 и 320', () => {
    expect(claimActionsFit({ row: 318, ...scaled })).toBe('stack');
    expect(claimActionsFit({ row: 288, ...scaled })).toBe('stack');
    expect(claimActionsFit({ row: 248, ...scaled })).toBe('stack');
  });

  it('узкое окно M-04 (~130 pt ряда): столбик; фраза не прячется и не сокращается', () => {
    expect(claimActionsFit({ row: 130, ...normal })).toBe('stack');
  });

  it('граница с запасом на округление: ровно влезает → ряд, на 1 pt меньше → столбик', () => {
    expect(CLAIM_FIT_SLACK).toBe(1);
    const exact = normal.cta + gap + normal.secondary + CLAIM_FIT_SLACK;
    expect(claimActionsFit({ row: exact, ...normal })).toBe('row');
    expect(claimActionsFit({ row: exact - 1, ...normal })).toBe('stack');
  });

  it('короткая пара «В профиль / Позже» остаётся рядом даже в узком окне', () => {
    const later = { cta: 112, gap, secondary: 60 };
    expect(claimActionsFit({ row: 288, ...later })).toBe('row'); // 360 dp
    expect(claimActionsFit({ row: 248, ...later })).toBe('row'); // 320 dp, самый узкий живой
    expect(claimActionsFit({ row: 130, ...later })).toBe('stack'); // M-04, там не влезает ничто
  });

  it('до замера (нули) — ряд: первый кадр разложит `flexWrap`, а он даёт ту же геометрию', () => {
    expect(claimActionsFit({ row: 0, ...normal })).toBe('row');
    expect(claimActionsFit({ row: 318, ...normal, cta: 0 })).toBe('row');
    expect(claimActionsFit({ row: 318, ...normal, secondary: 0 })).toBe('row');
  });
});

// ── Копирайт ──────────────────────────────────────────────────────────────────────────────────

describe('копирайт (§7)', () => {
  it('замок: ни «сосед», ни «рядом», ни «в твоём районе», ни «матч» ни в одной строке', () => {
    const banned = /сосед|рядом|в тво[её]м районе|матч/iu;
    for (const line of claimAllCopy()) {
      expect({ line, banned: banned.test(line) }).toEqual({ line, banned: false });
    }
  });

  it('без длинного тире (DESIGN.md Don\'ts)', () => {
    for (const line of claimAllCopy()) expect(line).not.toContain('—');
  });

  it('персона: хозяйка, а не хозяин', () => {
    for (const line of claimAllCopy()) expect(line).not.toMatch(/хозяин/iu);
  });

  it('a11y-имя крестика: «Скрыть», не «Отменить» — заявку он не отзывает', () => {
    expect(CLAIM_COPY.close).toBe('Скрыть');
    expect(claimAllCopy()).toContain(CLAIM_COPY.close); // под замком на запрещённые слова
  });

  it('новая строка «уже отправлена» под тем же замком; компакта и потолка заявок в копии нет', () => {
    expect(claimAllCopy()).toContain(CLAIM_COPY.already_sent_title);
    // Компактной строки и её CTA больше нет (owner 2026-09-03); потолок живых заявок снят —
    // копии под 422 request_limit тоже нет.
    for (const key of ['compact_cta', 'limit_title', 'limit_title_generic', 'limit_fallback', 'limit_cta']) {
      expect(CLAIM_COPY).not.toHaveProperty(key);
    }
  });

  it('второе действие только полной фразой: коротких ярлыков в таблице нет', () => {
    // owner 2026-09-03 отклонил укорачивание: «Оставить» не отвечает на вопрос «оставить где?».
    // Не влезает рядом с кнопкой — едет под неё (claimActionsFit), но текст остаётся целым.
    expect(CLAIM_COPY.secondary).toBe('Оставить в избранном');
    expect(CLAIM_COPY.insufficient_link).toBe('Отдать вещь →');
    expect(CLAIM_COPY.name_secondary).toBe('Позже');
    for (const key of ['secondary_short', 'insufficient_link_short']) {
      expect(CLAIM_COPY).not.toHaveProperty(key);
    }
  });

  it('заголовок с размером тем же хелпером, что на карточке', () => {
    expect(claimTitle({ title: 'Куртка Zara', size: 'APPAREL_44' })).toBe('Куртка Zara · р. 44');
    expect(claimTitle({ title: 'Сумка', size: null })).toBe('Сумка');
  });

  it('озвучка: с остатком и без, число не выдумываем', () => {
    expect(claimA11yShown(item, 15)).toBe(
      'Сохранила «Куртка Zara». 12 баллов, у тебя 15. Кнопка «Хочу забрать» отправит заявку хозяйке.',
    );
    expect(claimA11yShown(item, null)).toBe(
      'Сохранила «Куртка Zara». 12 баллов. Кнопка «Хочу забрать» отправит заявку хозяйке.',
    );
  });
});
