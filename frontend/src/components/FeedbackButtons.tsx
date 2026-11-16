import { useState } from "react";
import { api } from "../lib/api";
import { useApp } from "../context";
import type { TxnDetail } from "../lib/types";

export function FeedbackButtons({ id, onDone, size = "md" }: { id: number; onDone?: (t: TxnDetail) => void; size?: "sm" | "md" }) {
  const { refresh, toast } = useApp();
  const [busy, setBusy] = useState<string | null>(null);
  const act = async (action: string) => {
    setBusy(action);
    try {
      const r = await api.feedback(id, action);
      const extra = r.rescored.changed ? ` ${r.rescored.changed} other transaction${r.rescored.changed > 1 ? "s were" : " was"} re-scored (${r.rescored.lowered} lower, ${r.rescored.raised} higher).` : "";
      toast(`${r.message}${extra}`, "success");
      refresh();
      onDone?.(r.transaction);
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(null);
    }
  };
  const pad = size === "sm" ? "px-3 py-1.5 text-xs" : "";
  return (
    <div className="flex flex-wrap gap-2">
      <button className={`btn btn-primary ${pad}`} disabled={!!busy} onClick={() => act("this_was_me")}>{busy === "this_was_me" ? "Saving…" : "This was me"}</button>
      <button className={`btn border border-rose-200 bg-white text-rose-700 hover:bg-rose-50 ${pad}`} disabled={!!busy} onClick={() => act("not_recognised")}>I don't recognise this</button>
      <button className={`btn btn-ghost ${pad}`} disabled={!!busy} onClick={() => act("review_later")}>Review later</button>
    </div>
  );
}
