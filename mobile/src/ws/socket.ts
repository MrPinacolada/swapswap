/**
 * WebSocket client for realtime server→client events (Sprint 3: `interest:created`).
 * QS-M9 (B-65): the JWT rides in the Sec-WebSocket-Protocol subprotocol (`['bearer', <jwt>]`), NOT
 * the URL query — a `?token=` lands in proxy/uvicorn access logs. The server echoes `bearer`.
 * Auto-reconnects with a fixed backoff. REST stays the source of truth; the socket is a nudge.
 */

import { AppState } from 'react-native';

const BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000';

/**
 * Волна 3 (5.5): «она в приложении». Пока приложение на переднем плане, раз в 30 с по сокету
 * уходит короткий пинг — сервер держит признак 75 с и не шлёт пуш о готовой примерке: карточка и
 * так придёт в ленту. В фоне пинга нет (сокет на Android живёт и там), поэтому признак гаснет сам.
 */
const FG_PING = '{"type":"fg"}';
const FG_EVERY_MS = 30_000;
let fgTimer: ReturnType<typeof setInterval> | null = null;

function pingForeground(): void {
  if (socket && socket.readyState === WebSocket.OPEN && AppState.currentState === 'active') {
    try {
      socket.send(FG_PING);
    } catch {
      // сокет закрывается — следующий откроется и пингнёт сам
    }
  }
}

function startFg(): void {
  if (fgTimer) clearInterval(fgTimer);
  pingForeground();
  fgTimer = setInterval(pingForeground, FG_EVERY_MS);
}

function stopFg(): void {
  if (fgTimer) clearInterval(fgTimer);
  fgTimer = null;
}

// Вернулась в приложение — сразу «я здесь», не дожидаясь следующего тика.
AppState.addEventListener('change', (state) => {
  if (state === 'active') pingForeground();
});

export interface WsMessage {
  type: string;
  [key: string]: unknown;
}

type Listener = (msg: WsMessage) => void;

/**
 * Откуда сокет берёт токен (B-79).
 *
 * Раньше `connectWs(token)` держал токен в замыкании и переподключался ИМ ЖЕ. Протухший access
 * отбивают на рукопожатии (в проде за сутки — 6 отказов `connection rejected`), и сокет уходил
 * долбить бэкофф заведомо мёртвым токеном: три… шесть… тридцать секунд, и так до тех пор, пока
 * REST случайно не обновит токен и React не пересоздаст эффект. Отсюда две функции вместо строки:
 * `current` читает токен в МОМЕНТ подключения, `ensureFresh` перед попыткой чинит его через тот же
 * одиночный полёт рефреша, что и REST (никакого своего `/auth/refresh` у сокета нет и быть не
 * должно — см. B-07/B-08).
 */
export interface WsAuth {
  /** Актуальный access прямо сейчас — из стора, не из замыкания. */
  current: () => string | null;
  /** Обновить access, если он протух; на живом токене — no-op. Общий single-flight с REST. */
  ensureFresh: () => Promise<string | null>;
}

let socket: WebSocket | null = null;
let reconnect: ReturnType<typeof setTimeout> | null = null;
let attempts = 0; // consecutive failed connects → exponential backoff
let auth: WsAuth | null = null;
const listeners = new Set<Listener>();

function url(): string {
  return `${BASE_URL.replace(/^http/, 'ws')}/ws`;
}

/** Close the live socket without resetting backoff (used both on reconnect and teardown). */
function closeSocket(): void {
  stopFg();
  if (socket) {
    socket.onclose = null; // suppress reconnect on an intentional close
    socket.close();
    socket = null;
  }
}

export function connectWs(source: WsAuth): void {
  auth = source;
  if (reconnect) {
    clearTimeout(reconnect);
    reconnect = null;
  }
  closeSocket();
  open();
}

function open(): void {
  const source = auth;
  if (!source) return;
  const token = source.current();
  if (!token) {
    // Токена нет вовсе (офлайн-старт: сессия жива, access ещё не подняли). Не открываем сокет
    // без авторизации — ждём бэкофф, там `ensureFresh` попробует его добыть.
    schedule();
    return;
  }
  // QS-M9: the token travels as a WS subprotocol (kept out of the URL/logs); server echoes 'bearer'.
  const ws = new WebSocket(url(), ['bearer', token]);
  socket = ws;
  ws.onopen = () => {
    attempts = 0; // a real connection resets the backoff
    startFg();
    // Синтетическое «сокет открыт»: пока его не было, события терялись, и экраны догружают своё
    // (Нить — после последнего известного, волна 4, 6.5). Остальные слушатели тип не знают.
    listeners.forEach((l) => l({ type: 'ws:open' }));
  };
  ws.onmessage = (e: WebSocketMessageEvent) => {
    try {
      const msg = JSON.parse(String(e.data)) as WsMessage;
      listeners.forEach((l) => l(msg));
    } catch {
      // ignore malformed frames
    }
  };
  ws.onclose = () => {
    socket = null;
    stopFg();
    schedule();
  };
  ws.onerror = () => ws.close(); // onclose handles the reconnect
}

/**
 * Exponential backoff (3s → 6s → … → 30s cap). A dead/expired token is rejected at the handshake
 * and closes instantly; without backoff this hammered the server every 3s. The real session-death
 * signal STILL comes from REST: a 401 → signOut → token=null → disconnectWs. Сокет сам сессию не
 * хоронит и не воскрешает — он только перестал возить с собой заведомо мёртвый токен (B-79).
 */
function schedule(): void {
  const delay = Math.min(30_000, 3000 * 2 ** attempts);
  attempts += 1;
  reconnect = setTimeout(() => void revive(), delay);
}

async function revive(): Promise<void> {
  reconnect = null;
  const source = auth;
  if (!source) return;
  // Чиним токен ПЕРЕД попыткой: на живом токене это две проверки без сети, на протухшем —
  // общий с REST одиночный рефреш. Отказ (нет сети, сервер лежит) не трогает бэкофф: следующая
  // попытка будет позже и, возможно, удачнее.
  await source.ensureFresh().catch(() => null);
  if (auth !== source) return; // сессию за это время сменили или погасили — не оживляем чужую
  open();
}

export function disconnectWs(): void {
  auth = null;
  if (reconnect) {
    clearTimeout(reconnect);
    reconnect = null;
  }
  closeSocket();
  attempts = 0; // intentional disconnect → fresh backoff next session
}

/**
 * Короткий литерал серверу (волна 4, 1.6: «она на экране Нити»). Сервер разбирает только
 * литералы до 32 символов без JSON-парсинга и сам режет частоту. Сокета нет — `false`: признак
 * просто не продлится, пуш о готовом ответе уйдёт, как будто экран закрыт.
 */
export function sendWs(text: string): boolean {
  if (!socket || socket.readyState !== WebSocket.OPEN) return false;
  try {
    socket.send(text);
    return true;
  } catch {
    return false;
  }
}

export function onWsMessage(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
