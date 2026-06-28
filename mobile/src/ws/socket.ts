/**
 * WebSocket client for realtime server→client events (Sprint 3: `interest:created`).
 * JWT goes in the handshake query (`/ws?token=`). Auto-reconnects with a fixed backoff.
 * REST stays the source of truth; the socket is a best-effort nudge.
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

function url(token: string): string {
  return `${BASE_URL.replace(/^http/, 'ws')}/ws?token=${encodeURIComponent(token)}`;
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
  const ws = new WebSocket(url(token));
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
