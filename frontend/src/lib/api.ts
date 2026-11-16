import type { Alert, AlertRow, AssistantReply, Dashboard, IngestSummary, Monitoring, Network, Profile, Scoring, TxnDetail, TxnPage } from "./types";

export class ApiError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError("Can't reach the server. Is the backend running on port 8000?");
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail)) msg = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch { /* ignore */ }
    throw new ApiError(msg);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body?: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body),
});

export interface SimulateInput { merchant: string; amount: number; datetime?: string; category?: string; location?: string; type?: string }

export const api = {
  dashboard: (month?: string) => request<Dashboard>(`/dashboard${month ? `?month=${month}` : ""}`),
  profile: () => request<Profile>("/profile"),
  transactions: (params: Record<string, string | number | undefined>) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => v !== undefined && v !== "" && q.set(k, String(v)));
    return request<TxnPage>(`/transactions?${q}`);
  },
  categories: () => request<{ categories: string[]; count: number }>("/transactions/meta"),
  transaction: (id: number) => request<TxnDetail>(`/transactions/${id}`),
  alerts: () => request<{ count: number; items: Alert[]; pattern_count: number; patterns: AlertRow[] }>("/alerts"),
  dismissAlert: (id: number) => request<{ status: string }>(`/alerts/${id}/dismiss`, json("POST")),
  monitoring: () => request<Monitoring>("/monitoring"),
  network: () => request<Network>("/network"),
  feedback: (id: number, action: string) =>
    request<{ message: string; learned: string[]; rescored: { changed: number; lowered: number; raised: number }; transaction: TxnDetail }>(`/transactions/${id}/feedback`, json("POST", { action })),
  simulate: (input: SimulateInput) => request<TxnDetail>("/transactions/simulate", json("POST", input)),
  streamNext: () => request<TxnDetail>("/stream/next", json("POST")),
  uploadCsv: (file: File, replace: boolean) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("replace", String(replace));
    return request<IngestSummary>("/ingest/csv", { method: "POST", body: fd });
  },
  loadSample: () => request<IngestSummary>("/ingest/sample", json("POST")),
  clearData: () => request<{ status: string }>("/data", { method: "DELETE" }),
  ask: (question: string) => request<AssistantReply>("/assistant", json("POST", { question })),
  suggestions: () => request<{ suggestions: string[] }>("/assistant/suggestions"),
  scoring: () => request<Scoring>("/config/scoring"),
  updateScoring: (body: Record<string, unknown>) => request<Scoring>("/config/scoring", json("PUT", body)),
  resetScoring: () => request<Scoring>("/config/scoring", { method: "DELETE" }),
};
