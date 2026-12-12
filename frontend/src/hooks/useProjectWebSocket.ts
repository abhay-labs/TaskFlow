import { useEffect, useRef, useState } from "react";
import { getAccessToken } from "@/services/api-client";
import type { RealtimeEventEnvelope } from "@/types/stage4";

interface UseProjectWebSocketOptions {
  orgId?: string | null;
  channel?: string | null;
  enabled?: boolean;
  onEvent: (event: RealtimeEventEnvelope) => void;
}

export function buildWebSocketUrl(orgId: string, channel: string, token: string): string {
  const apiBase = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const basePath = apiBase.startsWith("http")
    ? apiBase.replace(/^http/, "ws")
    : `${proto}//${window.location.host}${apiBase}`;
  const sp = new URLSearchParams({ org_id: orgId, channel, token });
  return `${basePath}/ws/subscribe?${sp.toString()}`;
}

export function useProjectWebSocket({
  orgId,
  channel,
  enabled = true,
  onEvent,
}: UseProjectWebSocketOptions) {
  const [status, setStatus] = useState<"disconnected" | "connecting" | "connected">("disconnected");
  const seenEventsRef = useRef<Set<string>>(new Set());
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    const token = getAccessToken();
    if (!enabled || !orgId || !channel || !token || typeof WebSocket === "undefined") {
      setStatus("disconnected");
      return;
    }

    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let pingTimer: ReturnType<typeof setInterval> | null = null;
    let ws: WebSocket | null = null;
    let attempt = 0;

    const connect = () => {
      if (cancelled) return;
      const currentToken = getAccessToken();
      if (!currentToken) {
        setStatus("disconnected");
        return;
      }
      setStatus("connecting");
      const url = buildWebSocketUrl(orgId, channel, currentToken);
      ws = new WebSocket(url);

      ws.onopen = () => {
        if (cancelled) return;
        attempt = 0;
        setStatus("connected");
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send("ping");
          }
        }, 25000);
      };

      ws.onmessage = (msg) => {
        if (cancelled) return;
        try {
          const data = JSON.parse(String(msg.data));
          if (data?.type === "subscribed" || data?.type === "pong") {
            return;
          }
          if (data?.event_id) {
            if (seenEventsRef.current.has(data.event_id)) {
              return;
            }
            seenEventsRef.current.add(data.event_id);
            if (seenEventsRef.current.size > 300) {
              const first = seenEventsRef.current.values().next().value;
              if (first) seenEventsRef.current.delete(first);
            }
            onEventRef.current(data as RealtimeEventEnvelope);
          }
        } catch {
          // Ignore malformed keepalive frames
        }
      };

      ws.onerror = () => {
        // Trigger reconnect via onclose
      };

      ws.onclose = (evt) => {
        if (pingTimer) {
          clearInterval(pingTimer);
          pingTimer = null;
        }
        if (cancelled) return;
        setStatus("disconnected");
        // Do not auto-retry permanent auth/permission close codes (4401 / 4403 / 4404)
        if (evt.code === 4401 || evt.code === 4403 || evt.code === 4404) {
          return;
        }
        const delayMs = Math.min(15000, 1000 * Math.pow(2, attempt));
        attempt += 1;
        retryTimer = setTimeout(connect, delayMs);
      };
    };

    connect();

    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
      if (pingTimer) clearInterval(pingTimer);
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
      setStatus("disconnected");
    };
  }, [orgId, channel, enabled]);

  return { status };
}
