/**
 * Auto-reconnecting WebSocket client for DisasterFlow live telemetry (T-049).
 */

import { API_BASE, getToken } from "./client";

export interface RealtimeEvent {
  event: string;
  data: Record<string, any>;
  timestamp?: string;
}

export type RealtimeStatus = "connecting" | "connected" | "disconnected";

function buildWsUrl(): string {
  const wsBase = API_BASE.replace(/^http/, "ws");
  const token = getToken();
  return token ? `${wsBase}/ws?token=${encodeURIComponent(token)}` : `${wsBase}/ws`;
}

export class RealtimeClient {
  private ws: WebSocket | null = null;
  private pingTimer: number | null = null;
  private reconnectTimer: number | null = null;
  private reconnectDelayMs = 2000;
  private intentionallyClosed = false;
  private onEvent: (ev: RealtimeEvent) => void;
  private onStatusChange: (status: RealtimeStatus) => void;

  constructor(
    onEvent: (ev: RealtimeEvent) => void,
    onStatusChange: (status: RealtimeStatus) => void
  ) {
    this.onEvent = onEvent;
    this.onStatusChange = onStatusChange;
  }

  connect(): void {
    if (this.intentionallyClosed) return;
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    this.onStatusChange("connecting");
    try {
      const ws = new WebSocket(buildWsUrl());
      this.ws = ws;

      ws.onopen = () => {
        this.reconnectDelayMs = 2000;
        this.onStatusChange("connected");
        this.startPing();
      };

      ws.onmessage = (msgEvent) => {
        try {
          const parsed = JSON.parse(msgEvent.data);
          if (parsed && typeof parsed.event === "string") {
            this.onEvent({
              event: parsed.event,
              data: parsed.data || {},
              timestamp: parsed.timestamp,
            });
          }
        } catch {
          // Ignore malformed payloads
        }
      };

      ws.onerror = () => {
        // Error leads to onclose where reconnection is scheduled
      };

      ws.onclose = () => {
        this.stopPing();
        this.ws = null;
        this.onStatusChange("disconnected");
        if (!this.intentionallyClosed) {
          this.scheduleReconnect();
        }
      };
    } catch {
      this.onStatusChange("disconnected");
      this.scheduleReconnect();
    }
  }

  private startPing(): void {
    this.stopPing();
    this.pingTimer = window.setInterval(() => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send(JSON.stringify({ type: "ping" }));
      }
    }, 25000);
  }

  private stopPing(): void {
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer !== null) return;
    const delay = this.reconnectDelayMs;
    this.reconnectDelayMs = Math.min(this.reconnectDelayMs * 2, 30000);
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, delay);
  }

  close(): void {
    this.intentionallyClosed = true;
    this.stopPing();
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }
}
