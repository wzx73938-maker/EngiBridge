import type { ServerEvent } from './types';

export type EventStreamOptions = {
  baseUrl: string;
  token: string;
};

export function createEventStream({ baseUrl, token }: EventStreamOptions) {
  const listeners = new Set<(event: ServerEvent) => void>();
  let ws: WebSocket | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;

  const wsUrl = () => {
    const resolved = baseUrl || window.location.origin;
    const proto = resolved.startsWith('https') ? 'wss' : 'ws';
    const host = resolved.replace(/^https?:\/\//, '');
    return `${proto}://${host}/api/events?token=${encodeURIComponent(token)}`;
  };

  const connect = () => {
    if (closed || listeners.size === 0 || ws) {
      return;
    }
    const socket = new WebSocket(wsUrl());
    ws = socket;

    socket.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(String(msg.data)) as ServerEvent;
        for (const handler of listeners) {
          handler(parsed);
        }
      } catch {
        // Ignore malformed event frames
      }
    };

    socket.onclose = () => {
      ws = null;
      if (!closed && listeners.size > 0) {
        retryTimer = setTimeout(connect, 1000);
      }
    };

    socket.onerror = () => {
      socket.close();
    };
  };

  return {
    subscribe(handler: (event: ServerEvent) => void): () => void {
      listeners.add(handler);
      connect();
      return () => {
        listeners.delete(handler);
        if (listeners.size === 0) {
          closed = true;
          if (retryTimer) {
            clearTimeout(retryTimer);
            retryTimer = null;
          }
          ws?.close();
          ws = null;
        }
      };
    },
  };
}
