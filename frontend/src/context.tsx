import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

export type ToastKind = "info" | "success" | "error";
interface Toast { id: number; msg: string; kind: ToastKind }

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

  const toast = useCallback((msg: string, kind: ToastKind = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, msg, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5200);
  }, []);

  const value = useMemo<AppCtx>(() => ({
    refreshKey, refresh: () => setRefreshKey((k) => k + 1), openTxn: setTxnId, txnId, closeTxn: () => setTxnId(null),
    simulateOpen, setSimulateOpen, uploadOpen, setUploadOpen, toast, go,
  }), [refreshKey, txnId, simulateOpen, uploadOpen, toast, go]);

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
