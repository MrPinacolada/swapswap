/**
 * WebSocket client for realtime server→client events (Sprint 3: `interest:created`).
 * QS-M9 (B-65): the JWT rides in the Sec-WebSocket-Protocol subprotocol (`['bearer', <jwt>]`), NOT
 * the URL query — a `?token=` lands in proxy/uvicorn access logs. The server echoes `bearer`.
 * Auto-reconnects with a fixed backoff. REST stays the source of truth; the socket is a nudge.
 */

const BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000';

export interface WsMessage {
  type: string;
  [key: string]: unknown;
}

type Listener = (msg: WsMessage) => void;

let socket: WebSocket | null = null;
let reconnect: ReturnType<typeof setTimeout> | null = null;
let attempts = 0; // consecutive failed connects → exponential backoff
const listeners = new Set<Listener>();

function url(): string {
  return `${BASE_URL.replace(/^http/, 'ws')}/ws`;
}

/** Close the live socket without resetting backoff (used both on reconnect and teardown). */
function closeSocket(): void {
  if (socket) {
    socket.onclose = null; // suppress reconnect on an intentional close
    socket.close();
    socket = null;
  }
}

export function connectWs(token: string): void {
  if (reconnect) {
    clearTimeout(reconnect);
    reconnect = null;
  }
  closeSocket();
  // QS-M9: the token travels as a WS subprotocol (kept out of the URL/logs); server echoes 'bearer'.
  const ws = new WebSocket(url(), ['bearer', token]);
  socket = ws;
  ws.onopen = () => {
    attempts = 0; // a real connection resets the backoff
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
    // Exponential backoff (3s → 6s → … → 30s cap). A dead/expired token is rejected at the
    // handshake and closes instantly; without backoff this hammered the server every 3s. The
    // real session-death signal comes from REST: a 401 → signOut → token=null → disconnectWs.
    const delay = Math.min(30_000, 3000 * 2 ** attempts);
    attempts += 1;
    reconnect = setTimeout(() => connectWs(token), delay);
  };
  ws.onerror = () => ws.close(); // onclose handles the reconnect
}

export function disconnectWs(): void {
  if (reconnect) {
    clearTimeout(reconnect);
    reconnect = null;
  }
  closeSocket();
  attempts = 0; // intentional disconnect → fresh backoff next session
}

export function onWsMessage(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
