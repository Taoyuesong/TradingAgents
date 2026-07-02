<script setup lang="ts">
// Animated DAG. Single-stock: 15 agent nodes driven by agent_status events.
// Sector: 4 phase nodes driven by phase events. Node fill: pending=gray,
// in_progress=amber pulse, completed=green. Clicking a node jumps the report
// panel to the matching section.
import { computed } from 'vue'
import { VueFlow, type Node, type Edge, type NodeMouseEvent } from '@vue-flow/core'
import { Controls } from '@vue-flow/controls'
import { MiniMap } from '@vue-flow/minimap'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'
import '@vue-flow/minimap/dist/style.css'
import singleLayout from '@/assets/dag-layouts/single-stock.json'
import sectorLayout from '@/assets/dag-layouts/sector.json'
import { useRunStore } from '@/stores/run'

const store = useRunStore()

const STATUS_COLOR: Record<string, string> = {
  pending: '#3a4150',
  in_progress: '#f5a623',
  completed: '#4caf50',
}

const layout = computed(() => (store.kind === 'sector' ? sectorLayout : singleLayout))

// For single-stock, status comes from store.agents[nodeId]; for sector,
// from store.sectorPhases[nodeId].
function statusFor(nodeId: string): string {
  if (store.kind === 'sector') return store.sectorPhases[nodeId] || 'pending'
  return store.agents[nodeId] || 'pending'
}

// Map a node ID to the report section it corresponds to, so clicking a node
// jumps the report panel.
const NODE_TO_SECTION: Record<string, string> = {
  'Market Analyst': 'market_report',
  'Sentiment Analyst': 'sentiment_report',
  'News Analyst': 'news_report',
  'Fundamentals Analyst': 'fundamentals_report',
  'Research Manager': 'investment_plan',
  'Trader': 'trader_investment_plan',
  'Portfolio Manager': 'final_trade_decision',
  // Sector phase nodes
  'overview': 'sector_overview',
  'screening': 'screening',
  'comparison': 'comparison',
}
const SECTOR_NODE_TO_SECTION: Record<string, string> = {
  'overview': 'sector_overview',
  'screening': 'screening',
  'comparison': 'comparison',
}

function onNodeClick(e: NodeMouseEvent) {
  const id = e.node.id as string
  const section = store.kind === 'sector'
    ? SECTOR_NODE_TO_SECTION[id]
    : NODE_TO_SECTION[id]
  if (section && store.reportSections[section]) {
    store.activeSection = section
  }
}

const nodes = computed<Node[]>(() =>
  layout.value.nodes.map((n) => {
    const status = statusFor(n.id)
    const style: Record<string, string | number> = {
      background: STATUS_COLOR[status] || STATUS_COLOR.pending,
      color: '#fff',
      border: '1px solid rgba(255,255,255,0.15)',
      borderRadius: '10px',
      padding: '12px 18px',
      fontSize: '12px',
      fontWeight: 600,
      textAlign: 'center',
      width: store.kind === 'sector' ? 180 : 150,
      transition: 'background 0.4s ease',
      animation: status === 'in_progress' ? 'pulse 1.2s infinite' : 'none',
      opacity: status === 'pending' && !store.agents[n.id] && store.kind !== 'sector' ? 0.55 : 1,
      cursor: 'pointer',
    }
    return { id: n.id, position: n.position, data: { label: n.label }, style }
  }),
)

const edges = computed<Edge[]>(() =>
  layout.value.edges.map((e) => {
    const targetStatus = statusFor(e.target)
    return {
      ...e,
      animated: targetStatus === 'in_progress',
      style: { stroke: targetStatus === 'completed' ? '#4caf50' : '#445' },
    }
  }),
)
</script>

<template>
  <div class="dag-wrap">
    <VueFlow :nodes="nodes" :edges="edges" :fit-view-on-init="true" @node-click="onNodeClick">
      <Controls />
      <MiniMap pannable zoomable :node-color="(n: Node) => (n.style as any)?.background || '#3a4150'" />
    </VueFlow>
  </div>
</template>

<style scoped>
.dag-wrap { height: 100%; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; }
.dag-wrap :deep(.vue-flow__node) { cursor: default; }
@keyframes pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(245, 166, 35, 0.5); }
  50% { box-shadow: 0 0 0 8px rgba(245, 166, 35, 0); }
}
</style>
