// REST API client for the TradingAgents backend.

const BASE = '/api'

export interface ProviderOption { key: string; label: string }
export interface ModelOption { label: string; value: string }
export interface Defaults {
  llm_provider: string
  deep_think_llm: string
  quick_think_llm: string
  output_language: string
  pricing?: {
    deep?: { in_per_mtok: number; out_per_mtok: number } | null
    quick?: { in_per_mtok: number; out_per_mtok: number } | null
  }
}
export interface RunStarted { run_id: string; kind: string; ws_url: string }
export interface HistoryRun {
  kind: string; name: string; trade_date: string;
  region?: string | null; classification?: string | null;
  signal?: string | null; allocation?: string | null;
  state_path: string; report_dir?: string | null;
}
export interface MemoryEntry {
  date: string; ticker: string; rating: string; pending: boolean;
  raw?: string | null; alpha?: string | null; holding?: string | null;
  decision: string; reflection: string;
}

export interface SingleStockReq {
  ticker: string
  trade_date: string
  selected_analysts: string[]
  max_debate_rounds?: number
  output_language?: string
  llm_provider?: string
  deep_think_llm?: string
  quick_think_llm?: string
}

export interface SectorReq {
  board: string
  trade_date: string
  region: string
  classification: string
  top_n: number
  run_deep: boolean
}

async function jget<T>(path: string): Promise<T> {
  const r = await fetch(`${BASE}${path}`)
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json()
}

async function jpost<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json()
}

export const api = {
  health: () => jget<{ status: string; active_runs: number }>('/health'),
  providers: () => jget<ProviderOption[]>('/config/providers'),
  models: (provider: string, mode: string) =>
    jget<ModelOption[]>(`/config/models?provider=${provider}&mode=${mode}`),
  defaults: () => jget<Defaults>('/config/defaults'),
  startSingle: (req: SingleStockReq) => jpost<RunStarted>('/runs/single', req),
  startSector: (req: SectorReq) => jpost<RunStarted>('/runs/sector', req),
  cancelRun: (runId: string) => jpost<{ status: string }>(`/runs/${runId}/cancel`, {}),
  runs: () => jget<HistoryRun[]>('/runs'),
  runState: (statePath: string) => jget<Record<string, unknown>>(`/runs/state?state_path=${encodeURIComponent(statePath)}`),
  runEvents: (statePath: string) => jget<unknown[]>(`/runs/events?state_path=${encodeURIComponent(statePath)}`),
  memory: () => jget<MemoryEntry[]>('/memory'),
}

// Event types emitted by the backend WebSocket (mirror of tradingagents.stream_events).
export type StreamEvent =
  | { type: 'agent_status'; agent: string; status: 'pending' | 'in_progress' | 'completed' }
  | { type: 'message'; role: string; content: string }
  | { type: 'tool_call'; name: string; args: Record<string, unknown> }
  | { type: 'report_section'; section: string; content: string }
  | { type: 'stats'; llm_calls: number; tool_calls: number; tokens_in: number; tokens_out: number }
  | { type: 'final'; signal: string; final_state: Record<string, unknown> }
  | { type: 'error'; message: string; recoverable: boolean }
