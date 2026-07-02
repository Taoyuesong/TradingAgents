<script setup lang="ts">
// Per-stock results list for sector scans — each shortlisted stock with its
// rating, lighting up as per_stock_result events arrive.
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'
import { useRunStore } from '@/stores/run'

const md = new MarkdownIt({ breaks: true, linkify: true })
const store = useRunStore()

// Merge shortlist (expected order) with per_stock_results (as they arrive).
const rows = computed(() => {
  const byTicker = new Map(store.perStockResults.map((r) => [r.ticker, r]))
  return store.shortlist.map((s, i) => {
    const r = byTicker.get(s.ticker)
    return {
      ticker: s.ticker,
      name: s.name,
      index: i,
      done: !!r,
      rating: r?.rating || '...',
      thesis: r?.thesis || '',
    }
  })
})

const RATING_COLOR: Record<string, string> = {
  Buy: '#4caf50', Overweight: '#8bc34a', Hold: '#f5a623',
  Underweight: '#ff9800', Sell: '#e5534b', 'n/a': '#888',
}

const expanded = defineModel<number | null>('expanded', { default: null })
function toggle(i: number) {
  expanded.value = expanded.value === i ? null : i
}
</script>

<template>
  <div class="ps-list">
    <div class="ps-head">
      <span class="title">逐股深度分析</span>
      <span class="count">{{ store.perStockResults.length }}/{{ store.shortlist.length }} 完成</span>
    </div>
    <div class="rows">
      <div v-if="!rows.length" class="empty">等待选股结果…</div>
      <div v-for="r in rows" :key="r.ticker" class="row" :class="{ done: r.done }" @click="r.done && toggle(r.index)">
        <span class="idx">{{ r.index + 1 }}</span>
        <span class="tk mono">{{ r.ticker }}</span>
        <span class="nm">{{ r.name }}</span>
        <span class="rt" :style="{ color: RATING_COLOR[r.rating] || '#888' }">{{ r.rating }}</span>
        <span class="st">{{ r.done ? '✓' : '⏳' }}</span>
      </div>
    </div>
    <div v-if="expanded !== null && rows[expanded]?.thesis" class="thesis markdown" v-html="md.render(rows[expanded].thesis)" />
  </div>
</template>

<style scoped>
.ps-list { height: 100%; display: flex; flex-direction: column; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.ps-head { display: flex; align-items: baseline; gap: 10px; padding: 8px 14px; border-bottom: 1px solid var(--border); background: var(--bg-elev2); }
.ps-head .title { font-weight: 700; font-size: 13px; }
.ps-head .count { color: var(--text-dim); font-size: 11px; }
.rows { flex: 1; overflow-y: auto; }
.row { display: flex; align-items: center; gap: 10px; padding: 8px 14px; border-bottom: 1px solid var(--border); font-size: 13px; cursor: default; }
.row.done { cursor: pointer; }
.row.done:hover { background: var(--bg-elev2); }
.idx { color: var(--text-dim); width: 18px; }
.tk { font-weight: 600; }
.nm { color: var(--text-dim); flex: 1; }
.rt { font-weight: 700; }
.st { color: var(--text-dim); }
.row.done .st { color: var(--green); }
.empty { color: var(--text-dim); padding: 24px; text-align: center; font-size: 12px; }
.thesis { padding: 10px 14px; font-size: 12px; line-height: 1.55; border-top: 1px solid var(--border); max-height: 40%; overflow-y: auto; }
.mono { font-family: ui-monospace, monospace; }
</style>
