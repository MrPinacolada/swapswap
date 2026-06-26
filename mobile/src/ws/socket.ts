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
const listeners = new Set<Listener>();

function url(token: string): string {
  return `${BASE_URL.replace(/^http/, 'ws')}/ws?token=${encodeURIComponent(token)}`;
}

export function connectWs(token: string): void {
  disconnectWs();
  const ws = new WebSocket(url(token));
  socket = ws;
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
    reconnect = setTimeout(() => connectWs(token), 3000); // best-effort reconnect
  };
  ws.onerror = () => ws.close(); // onclose handles the reconnect
}

export function disconnectWs(): void {
  if (reconnect) {
    clearTimeout(reconnect);
    reconnect = null;
  }
  if (socket) {
    socket.onclose = null; // suppress reconnect on an intentional close
    socket.close();
    socket = null;
  }
}

export function onWsMessage(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
