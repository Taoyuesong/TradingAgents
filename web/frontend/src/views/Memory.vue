<script setup lang="ts">
// Memory browser (Focus 4): trading_memory.md entries — pending vs resolved + reflections.
// Resolved single-stock entries link to the matching run's replay.
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, type HistoryRun, type MemoryEntry } from '@/api'
import MarkdownIt from 'markdown-it'
const md = new MarkdownIt({ breaks: true, linkify: true })

const router = useRouter()
const entries = ref<MemoryEntry[]>([])
const runs = ref<HistoryRun[]>([])
const loading = ref(true)
const filter = ref('')

onMounted(async () => {
  try {
    [entries.value, runs.value] = await Promise.all([api.memory(), api.runs()])
  } finally { loading.value = false }
})

// Index: (ticker, date) → state_path, for linking memory entries to replays.
// runs.value is sorted newest-first, so keep the FIRST match per key (the
// most recent run for that ticker+date) — later iterations must not overwrite
// it with an older run (Bug #6).
const runIndex = computed(() => {
  const m = new Map<string, string>()
  for (const r of runs.value) {
    if (r.kind !== 'single') continue
    const key = `${r.name}|${r.trade_date}`
    if (!m.has(key)) m.set(key, r.state_path)
  }
  return m
})

function replayPath(e: MemoryEntry): string | null {
  if (e.pending || e.ticker.startsWith('sector:')) return null
  return runIndex.value.get(`${e.ticker}|${e.date}`) || null
}
function goReplay(e: MemoryEntry) {
  const s = replayPath(e)
  if (s) router.push({ name: 'replay', query: { state: s, kind: 'single' } })
}

const filtered = computed(() => {
  const q = filter.value.trim().toLowerCase()
  if (!q) return entries.value
  return entries.value.filter((e) => e.ticker.toLowerCase().includes(q))
})

const RATING_COLOR: Record<string, string> = {
  Buy: '#4caf50', Overweight: '#8bc34a', Hold: '#f5a623',
  Underweight: '#ff9800', Sell: '#e5534b',
}
</script>

<template>
  <div class="wrap">
    <h2>决策记忆 & 反思</h2>
    <p class="hint">trading_memory.md 中的决策记录：pending（待复盘）与 resolved（已复盘，可回放）。</p>
    <input v-model="filter" class="filter" placeholder="按 ticker 过滤…" />
    <div v-if="loading" class="empty">加载中…</div>
    <div v-else class="list">
      <div v-for="(e, i) in filtered" :key="i" class="entry" :class="{ pending: e.pending, sector: e.ticker.startsWith('sector:') }">
        <div class="head">
          <span class="date">{{ e.date }}</span>
          <span class="ticker mono">{{ e.ticker }}</span>
          <span class="rating" :style="{ color: RATING_COLOR[e.rating] || '#888' }">{{ e.rating }}</span>
          <span v-if="!e.pending" class="ret">raw {{ e.raw }} · α {{ e.alpha }} · {{ e.holding }}</span>
          <span v-else class="ret pending-tag">待复盘</span>
          <button v-if="replayPath(e)" class="replay-btn" @click="goReplay(e)">回放 →</button>
        </div>
        <details>
          <summary>决策详情</summary>
          <div class="body markdown" v-html="md.render(e.decision || '（无）')" />
          <div v-if="e.reflection" class="reflection">
            <div class="ref-title">反思</div>
            <div class="body markdown" v-html="md.render(e.reflection)" />
          </div>
        </details>
      </div>
    </div>
  </div>
</template>

<style scoped>
.wrap { max-width: 900px; margin: 24px auto; padding: 0 20px; }
h2 { font-size: 20px; margin: 0 0 4px; }
.hint { color: var(--text-dim); font-size: 13px; margin: 0 0 12px; }
.filter { width: 100%; background: var(--bg-elev); border: 1px solid var(--border); color: var(--text); padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; }
.list { display: flex; flex-direction: column; gap: 8px; }
.entry { background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; }
.entry.pending { border-left: 3px solid var(--amber); }
.entry.sector { border-left: 3px solid var(--accent); }
.head { display: flex; align-items: center; gap: 10px; font-size: 13px; }
.date { color: var(--text-dim); }
.ticker { font-weight: 600; }
.ret { color: var(--text-dim); font-size: 12px; }
.ret.pending-tag { color: var(--amber); }
.replay-btn { margin-left: auto; background: transparent; border: 1px solid var(--border); color: var(--accent); padding: 2px 10px; border-radius: 6px; cursor: pointer; font-size: 11px; }
.replay-btn:hover { background: var(--bg-elev2); }
.rating { font-weight: 700; }
details { margin-top: 8px; }
summary { cursor: pointer; color: var(--text-dim); font-size: 12px; }
.body { padding: 8px 0; font-size: 13px; line-height: 1.55; }
.reflection { margin-top: 8px; padding-top: 8px; border-top: 1px dashed var(--border); }
.ref-title { color: var(--accent); font-size: 12px; font-weight: 600; margin-bottom: 4px; }
.markdown :deep(h1),.markdown :deep(h2),.markdown :deep(h3){color:var(--text);}
.markdown :deep(table){border-collapse:collapse;width:100%;font-size:12px;}
.markdown :deep(th),.markdown :deep(td){border:1px solid var(--border);padding:3px 6px;}
.empty { color: var(--text-dim); padding: 24px; text-align: center; }
.mono { font-family: ui-monospace, monospace; }
</style>
