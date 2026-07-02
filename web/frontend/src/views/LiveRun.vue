<script setup lang="ts">
// Hero page: animated DAG + streaming report + debate arena + message/tool feed.
// The WebSocket is global (App.vue) so it survives navigation; this view just
// reads the store. On direct navigation / refresh, adopt the route's runId.
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useRunStore } from '@/stores/run'
import { api } from '@/api'
import StatsBar from '@/components/StatsBar.vue'
import DagPipeline from '@/components/DagPipeline.vue'
import ReportPanel from '@/components/ReportPanel.vue'
import DebateArena from '@/components/DebateArena.vue'
import PerStockList from '@/components/PerStockList.vue'
import AttributionPanel from '@/components/AttributionPanel.vue'

const props = defineProps<{ runId: string }>()
const router = useRouter()
const store = useRunStore()

const kindLabel = computed(() => (store.kind === 'sector' ? '板块扫描' : '单股分析'))
const connStatus = computed(() => store.connected ? '实时连接' : '连接中…')
const cancelling = ref(false)
async function cancelRun() {
  if (!store.runId || cancelling.value) return
  cancelling.value = true
  try { await api.cancelRun(store.runId) } catch { /* ignore — worker will stop anyway */ }
}

function exportReport() {
  // Build a Markdown digest from the current store state and download it.
  const lines: string[] = [`# TradingAgents Report`, ``]
  const name = (store.finalState as any)?.company_of_interest
    || (store.finalState as any)?.sector_of_interest || store.runId
  lines.push(`Subject: **${name}**  | Date: ${(store.finalState as any)?.trade_date || ''}  | Rating: **${store.signal || '—'}**`)
  lines.push(``)
  for (const [section, content] of Object.entries(store.reportSections)) {
    if (!content) continue
    lines.push(`## ${store.sectionLabel(section)}`, ``, content, ``)
  }
  const blob = new Blob([lines.join('\n')], { type: 'text/markdown' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${String(name).replace(/[^\w.-]+/g, '_')}_${Date.now()}.md`
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(() => {
  // Direct navigation / refresh: adopt the runId from the URL so the global
  // WS (re)connects to it. If we arrived here from NewRun, runId already
  // matches and we must NOT reset — preserve the in-flight state.
  if (store.runId !== props.runId) {
    store.reset()
    store.kind = props.runId.startsWith('sector-') ? 'sector' : 'single'
    store.runId = props.runId
  }
})

// Bottom panel tab: debate arena (or per-stock list for sector) vs attribution vs feed.
const bottomTab = ref<'debate' | 'attribution' | 'feed'>('debate')
// Auto-switch to attribution when it arrives (after the run completes).
watch(
  () => store.attribution ? 1 : 0,
  (n) => { if (n > 0) bottomTab.value = 'attribution' },
)

// Recent messages (last 30, newest first)
const recentMsgs = computed(() => [...store.messages].slice(-30).reverse())
const recentTools = computed(() => [...store.toolCalls].slice(-20).reverse())

const ROLE_COLOR: Record<string, string> = {
  User: '#4ea1ff', Agent: '#4caf50', Data: '#8b94a3', Control: '#f5a623', System: '#e5534b',
}
</script>

<template>
  <div class="live">
    <div class="action-bar">
      <button class="action-btn" @click="router.push('/run/new')">＋ 新建分析</button>
      <button v-if="!store.done" class="action-btn cancel" :disabled="cancelling" @click="cancelRun">
        {{ cancelling ? '停止中…' : '■ 停止' }}
      </button>
      <button class="action-btn" :disabled="!Object.keys(store.reportSections).length" @click="exportReport">⤓ 导出</button>
      <span class="run-kind">{{ kindLabel }}</span>
      <span class="conn-status" :class="{ ok: store.connected }">
        <span class="dot" />{{ connStatus }}
      </span>
      <span v-if="store.done" class="done-tag">✓ 已完成</span>
    </div>

    <StatsBar />

    <div class="grid">
      <div class="cell dag">
        <div class="cell-title">实时流水线</div>
        <DagPipeline />
      </div>

      <div class="cell report">
        <div class="cell-title">分析报告</div>
        <ReportPanel />
      </div>

      <div class="cell bottom">
        <div class="tabs">
          <button v-if="store.kind === 'single'" class="tab" :class="{ active: bottomTab === 'debate' }" @click="bottomTab = 'debate'">
            辩论竞技场
            <span v-if="store.investmentDebate.length + store.riskDebate.length" class="badge-count">
              {{ store.investmentDebate.length + store.riskDebate.length }}
            </span>
          </button>
          <button v-else class="tab" :class="{ active: bottomTab === 'debate' }" @click="bottomTab = 'debate'">
            逐股列表
            <span v-if="store.perStockResults.length" class="badge-count">{{ store.perStockResults.length }}</span>
          </button>
          <button class="tab" :class="{ active: bottomTab === 'attribution' }" @click="bottomTab = 'attribution'">
            决策归因
            <span v-if="store.attribution" class="badge-count">✓</span>
          </button>
          <button class="tab" :class="{ active: bottomTab === 'feed' }" @click="bottomTab = 'feed'">
            消息 & 工具
          </button>
        </div>
        <div class="bottom-body">
          <PerStockList v-if="store.kind === 'sector'" v-show="bottomTab === 'debate'" />
          <DebateArena v-else v-show="bottomTab === 'debate'" />
          <AttributionPanel v-show="bottomTab === 'attribution'" />
          <div v-show="bottomTab === 'feed'" class="feed-body">
            <div v-for="(m, i) in recentTools" :key="'t'+i" class="feed-row tool">
              <span class="ts">{{ m.ts }}</span>
              <span class="badge tool-badge">🔧 {{ m.name }}</span>
              <span class="args">{{ JSON.stringify(m.args).slice(0, 80) }}</span>
            </div>
            <div v-for="(m, i) in recentMsgs" :key="'m'+i" class="feed-row">
              <span class="ts">{{ m.ts }}</span>
              <span class="badge" :style="{ background: ROLE_COLOR[m.role] || '#888' }">{{ m.role }}</span>
              <span class="content">{{ m.content.slice(0, 120) }}</span>
            </div>
            <div v-if="!recentMsgs.length && !recentTools.length" class="empty">等待事件…</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.live { display: flex; flex-direction: column; gap: 12px; padding: 12px; height: 100%; }
.action-bar { display: flex; align-items: center; gap: 14px; }
.action-btn { background: var(--bg-elev); border: 1px solid var(--border); color: var(--accent); padding: 6px 14px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600; }
.action-btn:hover { background: var(--bg-elev2); }
.action-btn.cancel { color: var(--red); }
.action-btn.cancel:disabled { opacity: 0.5; cursor: default; }
.run-kind { font-size: 14px; font-weight: 700; }
.conn-status { margin-left: auto; display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-dim); }
.conn-status .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--red); }
.conn-status.ok .dot { background: var(--green); }
.done-tag { color: var(--green); font-size: 12px; font-weight: 600; }
.grid { flex: 1; min-height: 0; display: grid; grid-template-columns: 1.6fr 1fr; grid-template-rows: 1fr 0.55fr; gap: 12px; }
.cell { display: flex; flex-direction: column; min-height: 0; }
.cell.dag { grid-column: 1; grid-row: 1; }
.cell.report { grid-column: 2; grid-row: 1 / span 2; }
.cell.bottom { grid-column: 1; grid-row: 2; }
.cell-title { font-size: 12px; color: var(--text-dim); margin-bottom: 6px; text-transform: uppercase; letter-spacing: 0.5px; }
.cell > :deep(*:not(.cell-title):not(.tabs):not(.bottom-body)) { flex: 1; min-height: 0; }
.tabs { display: flex; gap: 2px; margin-bottom: 6px; }
.tab { background: var(--bg-elev2); border: 1px solid var(--border); color: var(--text-dim); padding: 5px 14px; border-radius: 8px 8px 0 0; cursor: pointer; font-size: 12px; display: flex; align-items: center; gap: 6px; }
.tab.active { background: var(--bg-elev); color: var(--text); border-bottom-color: var(--bg-elev); }
.badge-count { background: var(--accent); color: #fff; border-radius: 10px; padding: 0 6px; font-size: 10px; }
.bottom-body { flex: 1; min-height: 0; }
.feed-body { height: 100%; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; overflow: auto; padding: 8px; }
.feed-row { display: flex; align-items: center; gap: 8px; padding: 3px 4px; font-size: 12px; }
.feed-row .ts { color: var(--text-dim); width: 56px; flex: 0 0 56px; }
.feed-row .badge { color: #fff; border-radius: 4px; padding: 1px 6px; font-size: 10px; flex: 0 0 auto; }
.feed-row .tool-badge { background: #555; }
.feed-row .content, .feed-row .args { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.feed-row .args { color: var(--text-dim); }
.empty { color: var(--text-dim); padding: 12px; text-align: center; }
</style>
