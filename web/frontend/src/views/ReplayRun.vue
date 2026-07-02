<script setup lang="ts">
// Replay view with a timeline scrubber: loads the recorded event stream
// (events_<date>.jsonl) and replays it event-by-event into the store, so the
// DAG lights up and reports grow just like a live run. Falls back to a static
// loadReplay when no event stream was recorded.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '@/api'
import { useRunStore } from '@/stores/run'
import DagPipeline from '@/components/DagPipeline.vue'
import ReportPanel from '@/components/ReportPanel.vue'
import DebateArena from '@/components/DebateArena.vue'
import AttributionPanel from '@/components/AttributionPanel.vue'

const route = useRoute()
const router = useRouter()
const store = useRunStore()

const statePath = String(route.query.state || '')
const kind = String(route.query.kind || 'single')
const loading = ref(true)
const err = ref<string | null>(null)
const meta = ref<{ name?: string; date?: string }>({})

const events = ref<any[]>([])
const hasEvents = ref(false)
const cursor = ref(0)        // number of events applied
const playing = ref(false)
const speed = ref(2)         // events per second
let timer: number | undefined

const total = computed(() => events.value.length)
const progress = computed(() => (total.value ? Math.round((cursor.value / total.value) * 100) : 0))

onMounted(async () => {
  if (!statePath) { err.value = 'missing state param'; loading.value = false; return }
  try {
    const data = await api.runState(statePath)
    meta.value = {
      name: String(data.company_of_interest || data.sector_of_interest || ''),
      date: String(data.trade_date || ''),
    }
    // Try to load the recorded event stream for timeline replay.
    try {
      const evs = await api.runEvents(statePath)
      if (Array.isArray(evs) && evs.length) {
        events.value = evs
        hasEvents.value = true
        store.reset()
        store.kind = kind === 'sector' ? 'sector' : 'single'
        applyUpTo(0)
      } else {
        // No event stream → static replay from the persisted final state.
        if (kind === 'sector') store.loadSectorReplay(data)
        else store.loadReplay(data)
      }
    } catch {
      // events endpoint 404 → static replay
      if (kind === 'sector') store.loadSectorReplay(data)
      else store.loadReplay(data)
    }
  } catch (e: any) {
    err.value = String(e.message || e)
  } finally {
    loading.value = false
  }
})
onUnmounted(() => { if (timer) window.clearInterval(timer) })

function applyUpTo(n: number) {
  // Reset to a clean replay state, then apply events[0..n).
  store.reset()
  store.kind = kind === 'sector' ? 'sector' : 'single'
  const slice = events.value.slice(0, n)
  for (const ev of slice) store.applyEvent(ev)
  cursor.value = n
}

function seek(n: number) {
  playing.value = false
  if (timer) { window.clearInterval(timer); timer = undefined }
  applyUpTo(n)
}

function togglePlay() {
  if (playing.value) { playing.value = false; if (timer) window.clearInterval(timer); timer = undefined; return }
  if (cursor.value >= total.value) applyUpTo(0)
  playing.value = true
  const step = () => {
    if (cursor.value >= total.value) { playing.value = false; if (timer) window.clearInterval(timer); timer = undefined; return }
    store.applyEvent(events.value[cursor.value])
    cursor.value++
  }
  step()
  timer = window.setInterval(step, 1000 / speed.value)
}

const RATING_COLOR: Record<string, string> = {
  Buy: '#4caf50', Overweight: '#8bc34a', Hold: '#f5a623',
  Underweight: '#ff9800', Sell: '#e5534b',
}
const replayTitle = computed(() => hasEvents.value ? '时间线回放' : '完整回放')
</script>

<template>
  <div class="replay">
    <div class="replay-header">
      <button class="back" @click="router.push('/history')">← 返回历史</button>
      <div class="title">
        <span class="tag" :class="kind">{{ kind === 'sector' ? '板块回放' : '单股回放' }}</span>
        <span class="name">{{ meta.name }}</span>
        <span class="date" v-if="meta.date">{{ meta.date }}</span>
        <span class="mode">{{ replayTitle }}</span>
      </div>
      <div v-if="store.signal" class="signal" :style="{ color: RATING_COLOR[store.signal] || '#888' }">评级 {{ store.signal }}</div>
    </div>

    <!-- Timeline scrubber (only when an event stream was recorded) -->
    <div v-if="hasEvents && !loading" class="timeline">
      <button class="tl-btn" @click="togglePlay">{{ playing ? '⏸' : '▶' }}</button>
      <span class="tl-pos">{{ cursor }} / {{ total }}</span>
      <input class="tl-range" type="range" min="0" :max="total" :value="cursor" @input="seek(Number(($event.target as HTMLInputElement).value))" />
      <span class="tl-pct">{{ progress }}%</span>
      <label class="tl-speed">速度
        <select v-model.number="speed"><option :value="1">1×</option><option :value="2">2×</option><option :value="5">5×</option><option :value="10">10×</option></select>
      </label>
    </div>

    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="err" class="empty err">⚠ {{ err }}</div>

    <template v-else>
      <div class="grid">
        <div v-if="kind === 'single'" class="cell dag">
          <div class="cell-title">流水线</div>
          <DagPipeline />
        </div>
        <div class="cell report" :class="{ 'full-width': kind === 'sector' }">
          <div class="cell-title">分析报告</div>
          <ReportPanel />
        </div>
        <div v-if="kind === 'single'" class="cell debate">
          <div class="cell-title">辩论 / 归因</div>
          <AttributionPanel v-if="store.attribution" />
          <DebateArena v-else />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.replay { display: flex; flex-direction: column; gap: 10px; padding: 12px; height: 100%; }
.replay-header { display: flex; align-items: center; gap: 14px; }
.back { background: var(--bg-elev); border: 1px solid var(--border); color: var(--text-dim); padding: 6px 12px; border-radius: 8px; cursor: pointer; }
.title { display: flex; align-items: center; gap: 10px; font-size: 15px; }
.tag { padding: 2px 8px; border-radius: 10px; font-size: 11px; background: var(--bg-elev2); color: var(--text-dim); }
.tag.single { color: var(--accent); }
.tag.sector { color: var(--amber); }
.name { font-weight: 700; }
.date { color: var(--text-dim); font-size: 13px; }
.mode { color: var(--amber); font-size: 12px; margin-left: 6px; }
.signal { margin-left: auto; font-weight: 700; font-size: 16px; }
.timeline { display: flex; align-items: center; gap: 12px; padding: 8px 14px; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; }
.tl-btn { background: var(--accent); color: #fff; border: 0; width: 32px; height: 32px; border-radius: 8px; cursor: pointer; font-size: 14px; }
.tl-pos { color: var(--text-dim); font-size: 12px; font-variant-numeric: tabular-nums; }
.tl-range { flex: 1; }
.tl-pct { color: var(--text-dim); font-size: 12px; width: 36px; text-align: right; }
.tl-speed { font-size: 12px; color: var(--text-dim); display: flex; align-items: center; gap: 4px; }
.tl-speed select { background: var(--bg); border: 1px solid var(--border); color: var(--text); border-radius: 4px; padding: 2px; }
.grid { flex: 1; min-height: 0; display: grid; grid-template-columns: 1.6fr 1fr; grid-template-rows: 1fr 0.55fr; gap: 10px; }
.cell { display: flex; flex-direction: column; min-height: 0; }
.cell.dag { grid-column: 1; grid-row: 1; }
.cell.report { grid-column: 2; grid-row: 1 / span 2; }
.cell.report.full-width { grid-column: 1 / span 2; grid-row: 1; }
.cell.debate { grid-column: 1; grid-row: 2; }
.cell-title { font-size: 12px; color: var(--text-dim); margin-bottom: 6px; text-transform: uppercase; letter-spacing: 0.5px; }
.cell > :deep(*:not(.cell-title)) { flex: 1; min-height: 0; }
.empty { color: var(--text-dim); padding: 40px; text-align: center; }
.empty.err { color: var(--red); }
</style>
