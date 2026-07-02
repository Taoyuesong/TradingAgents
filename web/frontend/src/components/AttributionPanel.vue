<script setup lang="ts">
// Decision attribution: weighted factor bars showing why the rating came out.
// Fed by the post-run structured `attribution` event.
import { computed } from 'vue'
import { useRunStore } from '@/stores/run'

const store = useRunStore()

const SIGNAL_COLOR: Record<string, string> = {
  bullish: '#4caf50', neutral: '#9e9e9e', bearish: '#e5534b',
}
const SIGNAL_LABEL: Record<string, string> = {
  bullish: '看多', neutral: '中性', bearish: '看空',
}

const factors = computed(() => {
  const fs = store.attribution?.factors || []
  // Normalise weights so the longest bar is consistent regardless of LLM drift.
  const total = fs.reduce((s, f) => s + (f.weight || 0), 0) || 1
  return fs
    .map((f) => ({ ...f, pct: Math.round(((f.weight || 0) / total) * 100) }))
    .sort((a, b) => (b.weight || 0) - (a.weight || 0))
})
</script>

<template>
  <div class="attr">
    <div class="head">
      <span class="title">决策归因</span>
      <span v-if="store.attribution" class="summary">{{ store.attribution.summary }}</span>
    </div>
    <div class="body">
      <div v-if="!factors.length" class="empty">运行结束后将展示各因素对评级的贡献。</div>
      <div v-for="(f, i) in factors" :key="i" class="row">
        <span class="src">{{ f.source }}</span>
        <span class="bar-wrap">
          <span class="bar" :style="{ width: f.pct + '%', background: SIGNAL_COLOR[f.signal] || '#888' }" />
          <span class="pct">{{ f.pct }}%</span>
        </span>
        <span class="sig" :style="{ color: SIGNAL_COLOR[f.signal] || '#888' }">{{ SIGNAL_LABEL[f.signal] || f.signal }}</span>
        <span class="reason">{{ f.reason }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.attr { height: 100%; display: flex; flex-direction: column; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.head { display: flex; flex-direction: column; gap: 4px; padding: 8px 14px; border-bottom: 1px solid var(--border); background: var(--bg-elev2); }
.head .title { font-weight: 700; font-size: 13px; }
.head .summary { color: var(--text-dim); font-size: 12px; line-height: 1.4; }
.body { flex: 1; overflow-y: auto; padding: 10px 14px; display: flex; flex-direction: column; gap: 8px; }
.row { display: grid; grid-template-columns: 90px 1fr 44px; grid-template-rows: auto auto; gap: 4px 10px; align-items: center; }
.src { grid-row: 1; font-size: 12px; font-weight: 600; color: var(--accent); }
.bar-wrap { grid-row: 1; grid-column: 2; position: relative; height: 18px; background: var(--bg); border-radius: 4px; overflow: hidden; }
.bar { display: block; height: 100%; border-radius: 4px; transition: width 0.5s ease; }
.pct { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); font-size: 10px; color: #fff; mix-blend-mode: difference; }
.sig { grid-row: 1; grid-column: 3; font-size: 11px; font-weight: 600; }
.reason { grid-row: 2; grid-column: 1 / span 3; color: var(--text-dim); font-size: 11px; line-height: 1.4; }
.empty { color: var(--text-dim); padding: 20px; text-align: center; font-size: 12px; margin: auto; }
</style>
