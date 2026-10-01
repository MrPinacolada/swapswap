import { color } from '../theme';
import type { ChatMessage, Deal, DealStatus } from '../types/deal';
import { pluralRu } from './format';

export type DealRole = 'giver' | 'receiver';

/** Which side of the deal the current user is on (null if neither — shouldn't happen). */
export function dealRole(deal: Deal, userId: number | null): DealRole | null {
  if (userId == null) return null;
  if (deal.giver_id === userId) return 'giver';
  if (deal.receiver_id === userId) return 'receiver';
  return null;
}

/** True when the deal is waiting on THIS user's action (the «Твой ход» signal):
 * giver in AGREED («Я отдала»), receiver in GIVER_CONFIRMED («Я забрала»). */
export function isMyTurn(deal: Deal, userId: number | null): boolean {
  const role = dealRole(deal, userId);
  if (role === 'giver') return deal.status === 'AGREED';
  if (role === 'receiver') return deal.status === 'GIVER_CONFIRMED';
  return false;
}

/** Роль в строке списка — СЛОВОМ, а не только цветом: без подписи чип не читается ни скринридером,
 * ни человеком, ещё не выучившим give/accent-семантику (ux-гейт). Цвета — та же пара, что у
 * statusChip: зелёный = «отдаю» (единственная зелёная семантика в системе, DESIGN.md), роза =
 * «беру». Слова — из словаря продукта («Я отдала» / «Я забрала»), не новые термины.
 *
 * Роль рисуется КОНТУРОМ, а статус — заливкой, и это несущее различие, а не украшение: на залитой
 * пилюле «Отдаю» вставала ровно та же giveTint-плашка, что и у статуса «Передано», — два
 * неотличимых значка друг над другом с разным смыслом (видно на завершённых сделках отдающего,
 * самой частой строке истории). Форма разводит «кто я в этой сделке» и «что с ней происходит».
 * Бонусом контурный вариант держит текст на `surface`, а не на тинте: 7.0:1 против 5.9:1. */
export function roleChip(role: DealRole): { label: string; fg: string; border: string } {
  return role === 'giver'
    ? { label: 'Отдаю', fg: color.giveDeep, border: `${color.giveDeep}66` }
    : { label: 'Забираю', fg: color.accentDeep, border: `${color.accentDeep}66` };
}

/** Chat is writable while the deal is live; terminal deals are read-only history (D-25). */
export function isChatWritable(status: DealStatus): boolean {
  return status === 'AGREED' || status === 'GIVER_CONFIRMED' || status === 'DISPUTED';
}

/** #38/#39: только имя второй стороны — теплее в строке и короче. */
export const partnerFirstName = (name?: string | null): string | null =>
  name?.trim().split(/\s+/)[0] || null;

/** Цвет строки исхода: роль — той же парой, что `roleChip`/`statusChip` (зелёный «отдаю», роза
 *  «беру»); `muted` — нейтральная служебная строка. */
export type ClosedLineTone = 'give' | 'take' | 'muted';

/**
 * Одна строка исхода внизу закрытого чата (owner 2026-10-01: «три раза написано, что сделка
 * отменена или закрыта, надо чтобы было только один раз»).
 *
 * Было три упоминания подряд: системное сообщение чата («Сделка отменена.»), полоса DealActionBar
 * с тем же текстом и футер «Сделка закрыта. Чат сохранён.». Писать в закрытый чат нельзя, так что
 * системное сообщение всегда последнее в ленте и стоит прямо над полосами. Теперь исход называет
 * ОДНО место:
 * · последнее сообщение системное (отмена любой стороной, снятие модератором, автозачёт T6) —
 *   оно и есть исход, с причиной; футер говорит только «Чат сохранён как история»;
 * · обычное завершение («Я забрала») системного сообщения не пишет — футер несёт тёплую строку,
 *   которая раньше жила в полосе (#38);
 * · исход без системного сообщения (отказ на заявку, решение модератора по спору) — футер
 *   называет его сам.
 *
 * Получательнице тёплую строку даём только после её собственного «Я забрала» (`RECEIVER`). При
 * автозачёте под ней стоит «Вещь не получена?», при решении модератора — итог спора; «Спасибо!»
 * над ними спорило бы со ссылкой и с вердиктом (ux-гейт 2026-10-01).
 */
export function closedChatLine(args: {
  status: DealStatus;
  role: DealRole | null;
  partnerName?: string | null;
  settledBy: Deal['settled_by'];
  /** Последнее сообщение ленты чата — системное (`sender_id` null). */
  lastIsSystem: boolean;
}): { text: string; tone: ClosedLineTone } | null {
  const { status, role, settledBy, lastIsSystem } = args;
  // Заявка ещё ждёт ответа: чат закрыт, но исхода нет, и «отменена» было бы неправдой. Статус
  // называет полоса DealActionBar («Ждём подтверждения»).
  if (status !== 'COMPLETED' && status !== 'CANCELLED') return null;
  const who = partnerFirstName(args.partnerName);
  if (status === 'COMPLETED') {
    if (role === 'giver') {
      return {
        text: who ? `${who} забрала вещь. Спасибо, что отдала!` : 'Вещь передана. Спасибо, что отдала!',
        tone: 'give',
      };
    }
    if (role === 'receiver' && settledBy === 'RECEIVER') {
      return { text: who ? `${who} отдала тебе вещь. Спасибо!` : 'Вещь у тебя. Спасибо!', tone: 'take' };
    }
  }
  if (lastIsSystem) return { text: 'Чат сохранён как история.', tone: 'muted' };
  return {
    text: status === 'COMPLETED' ? 'Сделка завершена. Чат сохранён.' : 'Сделка отменена. Чат сохранён.',
    tone: 'muted',
  };
}

/** Отдаёт ли сервер профиль второй стороны в этом статусе (D-40).
 *
 * Зеркало `deal_service._PARTNER_VISIBLE_STATUSES`: `GET /deals/{id}/partner` отвечает 404 в
 * REQUESTED (заявка ещё не принята — знакомить стороны рано) и в CANCELLED, и это не сбой, а
 * контракт. Клиент спрашивал ручку всегда, поэтому каждое открытие отменённой сделки стоило
 * лишнего круга по сети и оставляло 404 в проде (14 штук за 31.08–03.09) — а на настоящую
 * поломку в этом логе после такого фона уже не посмотришь.
 *
 * Строкой-источником правды остаётся бэк: при расширении набора там правится и это. */
export function dealExposesPartner(status: DealStatus): boolean {
  return (
    status === 'AGREED' ||
    status === 'GIVER_CONFIRMED' ||
    status === 'DISPUTED' ||
    status === 'COMPLETED'
  );
}

// ── D-174: галки прочтения ─────────────────────────────────────────────────────────────────────

/** Одна галка — сообщение на сервере; две — собеседник открыл чат после него. */
export type ChatReceipt = 'sent' | 'read';

/**
 * Галка у пузыря или null, если её не рисуем вовсе: чужое и системное сообщение, ещё не
 * отправленное фото, и сделка, где не виден сам партнёр (после отмены — legal-гейт; тот же
 * принцип, что у профиля, D-40). Сервер в таких статусах флаг и сам не ставит, но одинарная
 * галка рисуется без него — её гасим здесь.
 *
 * «Прочитано» = флаг из истории ИЛИ знак из WS `deal:read`. Галку никогда не снимаем: ответ на
 * повтор фото приходит с `read_by_partner: false`, а знак собеседника назад не ходит.
 */
export function chatReceipt(
  msg: ChatMessage,
  ctx: { userId: number | null; status: DealStatus; partnerReadUpTo: number },
): ChatReceipt | null {
  if (msg.pending != null || msg.id <= 0) return null;
  if (ctx.userId == null || msg.sender_id !== ctx.userId) return null;
  if (!dealExposesPartner(ctx.status)) return null;
  return msg.read_by_partner || msg.id <= ctx.partnerReadUpTo ? 'read' : 'sent';
}

/**
 * Новейшее ОТРИСОВАННОЕ сообщение собеседника — до него и ставим свой знак (`up_to`). Блокер
 * BA: «прочитано» обязано быть правдой, поэтому знак не может уехать дальше того, что человек
 * видел. Свои и системные не нужны: счётчик непрочитанного их и так не считает.
 */
export function newestPartnerMessageId(
  messages: ChatMessage[] | null,
  userId: number | null,
): number | null {
  if (!messages || userId == null) return null;
  let newest: number | null = null;
  for (const m of messages) {
    const fromPartner = m.id > 0 && m.sender_id != null && m.sender_id !== userId;
    if (fromPartner && (newest == null || m.id > newest)) newest = m.id;
  }
  return newest;
}

/**
 * Догон открытого чата после возврата в приложение: из свежей первой страницы берём новые
 * сообщения и поставленные галки, остальное не трогаем. Строку целиком не подменяем: у фото там
 * новая presigned-ссылка, и кадр перекачался бы через blurhash-мигание. Галку не снимаем.
 */
export function mergeFreshPage(cur: ChatMessage[], page: ChatMessage[]): ChatMessage[] {
  const known = new Set(cur.map((m) => m.id));
  const readNow = new Set(page.filter((m) => m.read_by_partner).map((m) => m.id));
  const added = page.filter((m) => !known.has(m.id));
  let changed = added.length > 0;
  const updated = cur.map((m) => {
    if (m.read_by_partner || !readNow.has(m.id)) return m;
    changed = true;
    return { ...m, read_by_partner: true };
  });
  return changed ? [...added, ...updated] : cur;
}

/** Can THIS user cancel now (T4a/T4b)? Any side in AGREED; receiver-only in GIVER_CONFIRMED
 * (the giver can't cancel after «Я отдала» — sequencing). */
export function canCancel(deal: Deal, role: DealRole): boolean {
  if (deal.status === 'AGREED') return true;
  if (deal.status === 'GIVER_CONFIRMED') return role === 'receiver';
  return false;
}

/** Neutral cancel-shim copy (D-14: «показатель надёжности», never «штраф»). The receiver in
 * GIVER_CONFIRMED gets a hint to open a dispute instead if the item never arrived.
 *
 * Тексты до встречи переписаны (owner 2026-08-03). Раньше здесь всем подряд стояло «Это повлияет
 * на твой показатель надёжности» — приложение само отговаривало человека честно нажать
 * «Отменить». А промолчать было ДЕШЕВЛЕ: вещь просто висела вне ленты трое суток, то есть
 * физически не могла попасть в 72-часовую метрику. Продукт платил тому, кто ведёт себя хуже.
 *
 * Формулировка «если такое случается редко» — не смягчение, а правда: на бэке действует квота
 * честных отмен, сверх неё считается как раньше. Порог СОЗНАТЕЛЬНО не назван числом и не привязан
 * к стадии: назвать его — значит научить отменять ровно за минуту до дедлайна.
 *
 * Ветки разведены по ролям: 72-часовой таймаут бьёт только по получательнице, поэтому обещать
 * хозяйке те же последствия за молчание было бы враньём. */
export function cancelCopy(deal: Deal, role: DealRole): { title: string; body: string } {
  if (deal.status === 'GIVER_CONFIRMED' && role === 'receiver') {
    // Тут мягкость была бы ложью: после «Я отдала» отмена считается всегда и штраф остаётся.
    return {
      title: 'Отменить получение?',
      body: 'Передачу уже подтвердили с той стороны. Если вещь не дошла или с ней что-то не так — открой спор, его разбирает человек. Отмена сейчас закроет сделку и отразится на твоём показателе надёжности.',
    };
  }
  const returns =
    role === 'giver'
      ? 'Вещь вернётся в ленту, а баллы — получателю.'
      : 'Баллы вернутся тебе, а вещь — обратно в ленту.';
  return {
    title: 'Отменить сделку?',
    body: `${returns} Планы меняются, это бывает — если такое случается редко, на твоём показателе надёжности это почти не скажется. Если можешь, напиши пару слов в чат: так честнее.`,
  };
}

// Accept window for a «Хочу забрать» request — mirrors backend `deal_request_timeout_hours` (D-39).
// Past it, the expiry worker cancels the request and returns the item to the feed (T1c).
// D-174 (owner 2026-10-01): 6 → 12 ч. Это только подпись: сервер авторитетен, и до OTA старый
// бандл покажет «время истекло» между 6-м и 12-м часом при живой заявке, — поэтому бэк едет первым.
export const DEAL_REQUEST_TIMEOUT_HOURS = 12;

/** Short urgency label for the accept window, off the deal's `created_at`:
 * «осталось ~4 ч» · «меньше часа» · «время истекло». Drives the badge-less, push-less reminder
 * the ux-gate asked for (D-39) — visible in the DealRow «Хотят забрать» row and the accept-card. */
export function requestCountdownLabel(createdAt: string): string {
  const ms = new Date(createdAt).getTime() + DEAL_REQUEST_TIMEOUT_HOURS * 3_600_000 - Date.now();
  if (ms <= 0) return 'время истекло';
  if (ms < 3_600_000) return 'меньше часа';
  return `осталось ~${Math.ceil(ms / 3_600_000)} ч`;
}

const AUTO_SETTLE_HOURS = 72; // T6 window (D-20)

/** Hours until the giver-favour auto-settle (T6), or null if not applicable / already past. */
export function autoSettleHoursLeft(giverConfirmedAt: string | null): number | null {
  if (!giverConfirmedAt) return null;
  const deadline = new Date(giverConfirmedAt).getTime() + AUTO_SETTLE_HOURS * 3_600_000;
  const ms = deadline - Date.now();
  return ms <= 0 ? 0 : Math.ceil(ms / 3_600_000);
}

/**
 * Подпись статуса сделки для строки списка и шапки чата. Таблица владельца (favorites-2026-09-15
 * §4б, «пересмотреть имена статусов»): прежнее «Договорились» врало, сделка только открылась, а
 * «Ждём получателя» и «Передано» не говорили, с какой стороны на них смотрят. Поэтому подпись
 * знает роль: у завершённой сделки отдающая «Отдала», получательница «Забрала»; без роли (шапка
 * чата до загрузки партнёра, чужой список) остаётся нейтральное «Передано».
 */
export function dealStatusLabel(status: DealStatus, role?: DealRole | null): string {
  switch (status) {
    case 'REQUESTED':
      return 'Ждём ответа хозяйки';
    case 'AGREED':
      return 'Договариваетесь';
    case 'GIVER_CONFIRMED':
      return role === 'receiver' ? 'Подтверди получение' : 'Ждём подтверждения';
    case 'DISPUTED':
      // Владелец 2026-08-03: «непонятно, что именно на рассмотрении». Голое «На рассмотрении» не
      // называло событие и вдобавок совпадало с ярлыком вещи на нейромодерации (FavoriteCard) —
      // одна фраза про две разные вещи. Слово «спор» — то самое, которым флоу зовётся везде
      // ещё («Открыть спор», «Спор на рассмотрении у модератора»); ЖАЛОБА в продукте значит
      // другое (репорт на пользователя/сообщение, D-63), путать их нельзя.
      return 'Открыт спор';
    case 'COMPLETED':
      if (role === 'giver') return 'Отдала';
      if (role === 'receiver') return 'Забрала';
      return 'Передано';
    case 'CANCELLED':
      return 'Отменена';
  }
}

/** B-37: colour convention for a deal-status chip (shared by DealRow's terminal rows + the DealChat
 * header, so the two never drift). COMPLETED/GIVER_CONFIRMED = give-green «отдано» (the only green
 * semantic in the system, DESIGN.md); CANCELLED = muted neutral; DISPUTED = neutral-ink.
 *
 * Роль (favorites-2026-09-15 §4б): «Забрала» у получательницы красится розой «беру» — зелёный в
 * системе значит только «отдаю», и завершённая сделка с той стороны в зелёном чипе называла бы
 * человека отдающим. Спор остаётся чернилами на sunk в обеих ролях. */
export function statusChip(status: DealStatus, role?: DealRole | null): { bg: string; fg: string } {
  switch (status) {
    case 'COMPLETED':
      if (role === 'receiver') return { bg: color.accentTint, fg: color.accentDeep };
      return { bg: color.giveTint, fg: color.giveDeep };
    case 'GIVER_CONFIRMED':
      return { bg: color.giveTint, fg: color.giveDeep };
    case 'DISPUTED':
      return { bg: color.surfaceSunk, fg: color.ink };
    case 'CANCELLED':
      return { bg: color.surfaceSunk, fg: color.muted };
    default:
      return { bg: color.accentTint, fg: color.accentDeep };
  }
}

/** Через сколько часов после принятия тихое «Договариваетесь» у отдающей сменяется на
 * «Отметь передачу» (favorites-2026-09-15 §4б: «первые сутки, потом»). */
export const GIVER_AGREED_NUDGE_HOURS = 24;

/**
 * Подпись-напоминание отдающей в AGREED: null первые сутки после `accepted_at` (сделка только
 * открылась, торопить некуда), дальше «договорились N дн. назад», и строка рядом с ней зовёт
 * отметить передачу. Считается от `accepted_at`, не от `created_at`: заявка могла провисеть
 * часы до ответа, и это время не в счёт. Без даты (старый ответ сервера) напоминания нет: лучше
 * промолчать, чем дёргать по выдуманному сроку.
 */
export function giverAgreedNudge(acceptedAt: string | null, now: number = Date.now()): string | null {
  if (!acceptedAt) return null;
  const ms = now - new Date(acceptedAt).getTime();
  if (Number.isNaN(ms) || ms < GIVER_AGREED_NUDGE_HOURS * 3_600_000) return null;
  const days = Math.floor(ms / 86_400_000);
  return `договорились ${days} ${pluralRu(days, 'день', 'дня', 'дней')} назад`;
}

/** B-37: terminal deals (COMPLETED / CANCELLED) sink below the active ones in «Сделки». */
export function isTerminalDeal(status: DealStatus): boolean {
  return status === 'COMPLETED' || status === 'CANCELLED';
}
