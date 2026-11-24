import { getToken, type ActivityEvent } from "./api";

export type LiveEvent = ActivityEvent & { tenant?: string };
type Listener = (e: LiveEvent) => void;

/** One reconnecting WebSocket shared by the whole app. */
class LiveSocket {
  ws: WebSocket | null = null;
  private listeners = new Set<Listener>();
  private statusListeners = new Set<(up: boolean) => void>();
  private retry = 0;
  private ping: number | undefined;
  connected = false;

  connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const token = getToken();
    const ws = new WebSocket(`${proto}://${location.host}/ws${token ? `?token=${encodeURIComponent(token)}` : ""}`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.setStatus(true);
      this.ping = window.setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000);
    };
    ws.onmessage = (m) => {
      let ev: LiveEvent;
      try { ev = JSON.parse(m.data); } catch { return; }
      this.listeners.forEach((l) => { try { l(ev); } catch (err) { console.error(err); } });
    };
    ws.onclose = () => {
      window.clearInterval(this.ping);
      this.setStatus(false);
      this.retry = Math.min(this.retry + 1, 6);
      window.setTimeout(() => this.connect(), 400 * 2 ** this.retry);
    };
  }

  private setStatus(up: boolean) {
    this.connected = up;
    this.statusListeners.forEach((l) => l(up));
  }

  /** Tell the server what this human is looking at (shown to teammates as presence). */
  send(msg: Record<string, unknown>) {
    if (this.ws?.readyState === 1) this.ws.send(JSON.stringify(msg));
  }

  on(l: Listener) { this.listeners.add(l); return () => { this.listeners.delete(l); }; }
  onStatus(l: (up: boolean) => void) { this.statusListeners.add(l); return () => { this.statusListeners.delete(l); }; }
}

export const live = new LiveSocket();
