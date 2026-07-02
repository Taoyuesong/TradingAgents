// Pinia store: single event sink that drives the whole live-run UI.
// Vue 3 deep reactivity means every component reading these slices re-renders
// automatically when applyEvent mutates them — no manual subscription wiring.

import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'
import type { StreamEvent } from '@/api'

interface DebateTurn { speaker: string; content: string }
interface MessageRow { ts: string; role: string; content: string }
interface ToolRow { ts: string; name: string; args: Record<string, unknown> }

const SECTION_LABELS: Record<string, string> = {
  market_report: '市场分析',
  sentiment_report: '情绪分析',
  news_report: '新闻分析',
  fundamentals_report: '基本面',
  investment_plan: '研究团队决策',
  trader_investment_plan: '交易员计划',
  final_trade_decision: '组合经理决策',
}

// Speaker → debate phase mapping, derived from the section content the
// backend writes (the section content carries `### <Speaker> ...` headers).
const SPEAKER_TO_PHASE: Record<string, 'investment' | 'risk'> = {
  'Bull Researcher': 'investment',
  'Bear Researcher': 'investment',
  'Research Manager': 'investment',
  'Aggressive Analyst': 'risk',
  'Conservative Analyst': 'risk',
  'Neutral Analyst': 'risk',
  'Portfolio Manager': 'risk',
}

// Agent display name → report section key (for replay).
const ANALYST_REPORT_INV: Record<string, string> = {
  'Market Analyst': 'market_report',
  'Sentiment Analyst': 'sentiment_report',
  'News Analyst': 'news_report',
  'Fundamentals Analyst': 'fundamentals_report',
}

// Fixed agents that always run in a single-stock pipeline.
const FIXED_AGENTS_LIST = [
  'Bull Researcher', 'Bear Researcher', 'Research Manager', 'Trader',
  'Aggressive Analyst', 'Neutral Analyst', 'Conservative Analyst', 'Portfolio Manager',
]

const RATINGS_5 = ['Buy', 'Overweight', 'Hold', 'Underweight', 'Sell']
function parseRatingClient(text: string): string {
  if (!text) return ''
  const lower = text.toLowerCase()
  for (const r of RATINGS_5) if (lower.includes(r.toLowerCase())) return r
  return 'Hold'
}

function now(): string {
  return new Date().toLocaleTimeString('zh-CN', { hour12: false })
}

export const useRunStore = defineStore('run', () => {
  const runId = ref<string | null>(null)
  const kind = ref<'single' | 'sector'>('single')
  const connected = ref(false)
  const error = ref<string | null>(null)
  const done = ref(false)

  const agents = reactive<Record<string, string>>({}) // agent → status
  const reportSections = reactive<Record<string, string>>({})
  const activeSection = ref<string>('market_report')
  const messages = ref<MessageRow[]>([])
  const toolCalls = ref<ToolRow[]>([])
  const stats = reactive({ llm_calls: 0, tool_calls: 0, tokens_in: 0, tokens_out: 0 })
  // Pricing (USD per 1M tokens) fetched from /api/config/defaults once.
  const pricing = ref<{ deep?: { in_per_mtok: number; out_per_mtok: number } | null; quick?: { in_per_mtok: number; out_per_mtok: number } | null }>({})
  const signal = ref<string>('')
  const finalState = ref<Record<string, unknown> | null>(null)
  const investmentDebate = ref<DebateTurn[]>([])
  const riskDebate = ref<DebateTurn[]>([])
  // Decision attribution (factors → rating) from the post-run structured call.
  const attribution = ref<{ summary: string; factors: { source: string; signal: string; weight: number; reason: string }[] } | null>(null)

  // Sector-specific state.
  const sectorPhases = reactive<Record<string, string>>({}) // overview|screening|per_stock|comparison → status
  const shortlist = ref<{ ticker: string; name: string }[]>([])
  const perStockResults = ref<{ ticker: string; name: string; rating: string; thesis: string; index: number }[]>([])

  // Section labels include sector sections (mapped onto the same tab UI).
  const SECTOR_SECTION_LABELS: Record<string, string> = {
    sector_overview: '板块全景',
    screening: '选股结果',
    comparison: '横向对比',
  }
  function sectionLabel(s: string): string {
    return SECTION_LABELS[s] || SECTOR_SECTION_LABELS[s] || s
  }

  function reset() {
    runId.value = null
    connected.value = false
    error.value = null
    done.value = false
    for (const k of Object.keys(agents)) delete agents[k]
    for (const k of Object.keys(reportSections)) delete reportSections[k]
    activeSection.value = 'market_report'
    messages.value = []
    toolCalls.value = []
    stats.llm_calls = stats.tool_calls = stats.tokens_in = stats.tokens_out = 0
    // NOTE: pricing is app-level config fetched once by App.vue — do NOT
    // clear it here (reset() is called per-run; clearing would race with
    // the App.vue fetch and leave StatsBar without cost data).
    signal.value = ''
    finalState.value = null
    investmentDebate.value = []
    riskDebate.value = []
    attribution.value = null
    kind.value = 'single'
    for (const k of Object.keys(sectorPhases)) delete sectorPhases[k]
    shortlist.value = []
    perStockResults.value = []
    for (const k of Object.keys(lastDebateSeen)) delete lastDebateSeen[k]
  }

  // Delta-diff debate sections so the transcript only appends new turns
  // (the backend emits the full accumulated string each chunk).
  const lastDebateSeen: Record<string, string> = {}
  function pushDebateDelta(section: string, content: string) {
    // content looks like "### Aggressive Analyst Analysis\n<text>"
    const lines = content.split('\n')
    const headerLine = lines.find((l) => l.startsWith('### ')) || ''
    const speaker = headerLine.replace('### ', '').replace(/ Analysis| Decision/, '').trim()
    const body = lines.filter((l) => !l.startsWith('### ')).join('\n').trim()
    if (!speaker) return
    const phase = SPEAKER_TO_PHASE[speaker]
    if (!phase) return

    const prev = lastDebateSeen[speaker] || ''
    if (body === prev) return // re-sent unchanged (values mode) — no-op
    lastDebateSeen[speaker] = body

    const target = phase === 'investment' ? investmentDebate : riskDebate
    if (!prev || body.startsWith(prev)) {
      // grew by appending — emit only the new suffix
      const delta = body.slice(prev.length).trim()
      if (delta) target.value.push({ speaker, content: delta })
    } else {
      // history was replaced (e.g. judge overrode earlier text) — push full body
      target.value.push({ speaker, content: body })
    }
  }

  // Apply any event dict (single-stock StreamEvent or sector event).
  function applyEvent(ev: any) {
    switch (ev.type) {
      case 'agent_status':
        agents[ev.agent] = ev.status
        break
      case 'message':
        messages.value.push({ ts: now(), role: ev.role, content: ev.content })
        break
      case 'tool_call':
        toolCalls.value.push({ ts: now(), name: ev.name, args: ev.args })
        break
      case 'report_section':
        reportSections[ev.section] = ev.content
        activeSection.value = ev.section
        pushDebateDelta(ev.section, ev.content)
        break
      case 'stats':
        stats.llm_calls = ev.llm_calls
        stats.tool_calls = ev.tool_calls
        stats.tokens_in = ev.tokens_in
        stats.tokens_out = ev.tokens_out
        break
      case 'final':
        signal.value = ev.signal
        finalState.value = ev.final_state
        done.value = true
        break
      case 'attribution':
        attribution.value = ev.attribution
        break
      case 'error':
        error.value = ev.message
        if (!ev.recoverable) done.value = true
        break
      // ── Sector events ──────────────────────────────────────────────
      case 'phase':
        sectorPhases[ev.phase] = ev.status
        break
      case 'shortlist':
        shortlist.value = (ev.tickers || []).map((t: string, i: number) => ({
          ticker: t, name: (ev.names || [])[i] || '',
        }))
        break
      case 'per_stock_status':
        sectorPhases['per_stock'] = 'in_progress'
        break
      case 'per_stock_result': {
        const arr = perStockResults.value
        const idx = arr.findIndex((r) => r.ticker === ev.ticker)
        const row = { ticker: ev.ticker, name: ev.name, rating: ev.rating, thesis: ev.thesis, index: ev.index }
        if (idx >= 0) arr[idx] = row
        else arr.push(row)
        break
      }
    }
  }

  // Replay a persisted run from its full_states_log JSON (no WebSocket).
  // Populates agents (all completed), report sections, debate turns, and
  // signal so the same DagPipeline / ReportPanel / DebateArena components
  // render the historical run identically to a live one.
  function loadReplay(data: Record<string, unknown>) {
    reset()
    runId.value = 'replay'
    done.value = true

    // Analysts: mark those with non-empty reports as completed (i.e. selected),
    // others stay absent from the agents map (DagPipeline renders them dim).
    const analystReports: Record<string, string> = {
      'Market Analyst': String(data.market_report || ''),
      'Sentiment Analyst': String(data.sentiment_report || ''),
      'News Analyst': String(data.news_report || ''),
      'Fundamentals Analyst': String(data.fundamentals_report || ''),
    }
    for (const [agent, content] of Object.entries(analystReports)) {
      if (content) {
        agents[agent] = 'completed'
        reportSections[ANALYST_REPORT_INV[agent]] = content
      }
    }
    // Fixed agents: a finished run has them all completed.
    for (const a of FIXED_AGENTS_LIST) agents[a] = 'completed'

    // Research debate
    const ids = (data.investment_debate_state || {}) as Record<string, string>
    const bull = (ids.bull_history || '').trim()
    const bear = (ids.bear_history || '').trim()
    const rJudge = (ids.judge_decision || '').trim()
    if (bull) feedDebateSection('### Bull Researcher Analysis\n' + bull)
    if (bear) feedDebateSection('### Bear Researcher Analysis\n' + bear)
    if (rJudge) feedDebateSection('### Research Manager Decision\n' + rJudge)

    // Trader
    const traderPlan = String(data.trader_investment_plan || '').trim()
    if (traderPlan) reportSections['trader_investment_plan'] = traderPlan

    // Risk debate
    const rds = (data.risk_debate_state || {}) as Record<string, string>
    const agg = (rds.aggressive_history || '').trim()
    const con = (rds.conservative_history || '').trim()
    const neu = (rds.neutral_history || '').trim()
    const pJudge = (rds.judge_decision || '').trim()
    if (agg) feedDebateSection('### Aggressive Analyst Analysis\n' + agg)
    if (con) feedDebateSection('### Conservative Analyst Analysis\n' + con)
    if (neu) feedDebateSection('### Neutral Analyst Analysis\n' + neu)
    if (pJudge) {
      feedDebateSection('### Portfolio Manager Decision\n' + pJudge)
      reportSections['final_trade_decision'] = '### Portfolio Manager Decision\n' + pJudge
    }

    // Signal: parse from the final decision text.
    const decision = String(data.final_trade_decision || '')
    if (decision) {
      if (!reportSections['final_trade_decision']) reportSections['final_trade_decision'] = decision
      signal.value = parseRatingClient(decision)
    }
    finalState.value = data
    activeSection.value = 'final_trade_decision'
  }

  // Replay a sector scan from its scan_state JSON.
  function loadSectorReplay(data: Record<string, unknown>) {
    reset()
    runId.value = 'sector-replay'
    kind.value = 'sector'
    done.value = true
    const overview = String(data.sector_overview_report || '')
    const screening = String(data.screening_report || '')
    const comparison = String(data.comparison_report || '')
    if (overview) reportSections['sector_overview'] = overview
    if (screening) reportSections['screening'] = screening
    if (comparison) reportSections['comparison'] = comparison
    if (overview) activeSection.value = 'sector_overview'
    // Mark all sector phases completed.
    for (const p of ['overview', 'screening', 'per_stock', 'comparison']) sectorPhases[p] = 'completed'
    // Per-stock results from persisted data.
    const ps = (data.per_stock_results || []) as any[]
    perStockResults.value = ps.map((s, i) => ({
      ticker: s.ticker || '', name: s.name || '', rating: s.rating || 'n/a',
      thesis: s.thesis || s.final_decision || '', index: i,
    }))
    const d = data as any
    shortlist.value = (d.shortlist || []).map((t: string, i: number) => ({
      ticker: t, name: (d.shortlist_names || [])[i] || '',
    }))
    signal.value = String(d.allocation || '')
    finalState.value = data
  }

  function feedDebateSection(content: string) {
    // For replay, lastDebateSeen starts empty → pushDebateDelta pushes the
    // full body as one turn per speaker.
    pushDebateDelta('investment_plan', content)
  }

  return {
    runId, kind, connected, error, done,
    agents, reportSections, activeSection, sectionLabel, SECTION_LABELS,
    messages, toolCalls, stats, pricing, signal, finalState,
    investmentDebate, riskDebate, attribution,
    sectorPhases, shortlist, perStockResults,
    reset, applyEvent, loadReplay, loadSectorReplay,
  }
})
