import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "./lib/api";
import type { AlertRow, TxnDetail } from "./lib/types";

export type ToastKind = "info" | "success" | "error";
interface Toast { id: number; msg: string; kind: ToastKind }
export type LiveState = "off" | "live" | "paused";
export const LIVE_INTERVAL_MS = 7000;
export const ALERT_THRESHOLD = 61;

export interface LiveAlert { key: number; txn: TxnDetail }
export interface PatternPopup { key: number; alert: AlertRow }

interface AppCtx {
  refreshKey: number;
  refresh: () => void;
  openTxn: (id: number) => void;
  txnId: number | null;
  closeTxn: () => void;
  simulateOpen: boolean;
  setSimulateOpen: (v: boolean) => void;
  uploadOpen: boolean;
  setUploadOpen: (v: boolean) => void;
  toast: (msg: string, kind?: ToastKind) => void;
  go: (view: string) => void;
  // live monitoring
  live: LiveState;
  startLive: () => void;
  pauseLive: () => void;
  resumeLive: () => void;
  stopLive: () => void;
  liveEvents: TxnDetail[];
  liveCount: number;
  liveBusy: boolean;
  liveAlerts: LiveAlert[];
  patternPopups: PatternPopup[];
  dismissLiveAlert: (key: number) => void;
  dismissPatternPopup: (key: number) => void;
}

const Ctx = createContext<AppCtx | null>(null);
export const useApp = () => {
  const c = useContext(Ctx);
  if (!c) throw new Error("useApp outside provider");
  return c;
};

export function AppProvider({ children, go }: { children: ReactNode; go: (v: string) => void }) {
  const [refreshKey, setRefreshKey] = useState(0);
  const [txnId, setTxnId] = useState<number | null>(null);
  const [simulateOpen, setSimulateOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [live, setLive] = useState<LiveState>("off");
  const [liveEvents, setLiveEvents] = useState<TxnDetail[]>([]);
  const [liveCount, setLiveCount] = useState(0);
  const [liveBusy, setLiveBusy] = useState(false);
  const [liveAlerts, setLiveAlerts] = useState<LiveAlert[]>([]);
  const [patternPopups, setPatternPopups] = useState<PatternPopup[]>([]);
  const inflight = useRef(false);

  const toast = useCallback((msg: string, kind: ToastKind = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, msg, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5200);
  }, []);
  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);

  // One event: receive -> process through the pipeline -> update everything -> alert if risky.
  const tick = useCallback(async () => {
    if (inflight.current) return;
    inflight.current = true;
    setLiveBusy(true);
    try {
      const t = await api.streamNext();
      setLiveEvents((e) => [t, ...e].slice(0, 12));
      setLiveCount((c) => c + 1);
      refresh();
      if (t.risk_score >= ALERT_THRESHOLD) setLiveAlerts((a) => [{ key: t.id, txn: t }, ...a.filter((x) => x.key !== t.id)].slice(0, 3));
      (t.new_alerts ?? []).filter((a) => a.kind === "pattern").forEach((a) =>
        setPatternPopups((p) => [{ key: a.id, alert: a }, ...p.filter((x) => x.key !== a.id)].slice(0, 2)));
    } catch (e) {
      toast((e as Error).message, "error");
      setLive("paused");
    } finally {
      inflight.current = false;
      setLiveBusy(false);
    }
  }, [refresh, toast]);

  useEffect(() => {
    if (live !== "live") return;
    const id = window.setInterval(tick, LIVE_INTERVAL_MS);
    return () => window.clearInterval(id);
  }, [live, tick]);

  const startLive = useCallback(() => { setLive("live"); void tick(); }, [tick]);
  const resumeLive = useCallback(() => { setLive("live"); void tick(); }, [tick]);

  const value = useMemo<AppCtx>(() => ({
    refreshKey, refresh, openTxn: setTxnId, txnId, closeTxn: () => setTxnId(null),
    simulateOpen, setSimulateOpen, uploadOpen, setUploadOpen, toast, go,
    live, startLive, resumeLive, pauseLive: () => setLive("paused"), stopLive: () => { setLive("off"); setLiveEvents([]); setLiveCount(0); },
    liveEvents, liveCount, liveBusy, liveAlerts, patternPopups,
    dismissLiveAlert: (key) => setLiveAlerts((a) => a.filter((x) => x.key !== key)),
    dismissPatternPopup: (key) => setPatternPopups((a) => a.filter((x) => x.key !== key)),
  }), [refreshKey, refresh, txnId, simulateOpen, uploadOpen, toast, go, live, startLive, resumeLive, liveEvents, liveCount, liveBusy, liveAlerts, patternPopups]);

  return (
    <Ctx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed bottom-4 right-4 z-[80] flex w-[min(92vw,380px)] flex-col gap-2">
        {toasts.map((t) => (
          <div key={t.id} className={`anim-rise pointer-events-auto rounded-xl border px-4 py-3 text-sm shadow-lg ${
            t.kind === "error" ? "border-rose-200 bg-rose-50 text-rose-800" : t.kind === "success" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-slate-200 bg-white text-slate-800"}`}>
            {t.msg}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
