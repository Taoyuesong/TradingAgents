<script setup lang="ts">
// Top stats bar: live LLM/tool counters + tokens + elapsed timer + cost estimate.
import { computed, onUnmounted, ref } from 'vue'
import { useRunStore } from '@/stores/run'

const store = useRunStore()

const elapsed = ref(0)
let timer: number | undefined
const start = Date.now()
timer = window.setInterval(() => {
  if (!store.done) elapsed.value = Math.floor((Date.now() - start) / 1000)
}, 1000)
onUnmounted(() => window.clearInterval(timer))

const mmss = computed(() => {
  const m = String(Math.floor(elapsed.value / 60)).padStart(2, '0')
  const s = String(elapsed.value % 60).padStart(2, '0')
  return `${m}:${s}`
})
const tokIn = computed(() => (store.stats.tokens_in >= 1000 ? `${(store.stats.tokens_in / 1000).toFixed(1)}k` : String(store.stats.tokens_in)))
const tokOut = computed(() => (store.stats.tokens_out >= 1000 ? `${(store.stats.tokens_out / 1000).toFixed(1)}k` : String(store.stats.tokens_out)))

// Rough cost estimate: tokens × deep-model price (the deep model does the
// heavy lifting; treat as an upper-bound estimate, not a bill).
const cost = computed(() => {
  const p = store.pricing?.deep
  if (!p) return ''
  const usd = (store.stats.tokens_in / 1e6) * p.in_per_mtok + (store.stats.tokens_out / 1e6) * p.out_per_mtok
  if (usd <= 0) return ''
  return usd < 0.01 ? '<$0.01' : `$${usd.toFixed(2)}`
})

const RATING_COLOR: Record<string, string> = {
  Buy: '#4caf50', Overweight: '#8bc34a', Hold: '#f5a623',
  Underweight: '#ff9800', Sell: '#e5534b',
}
const signalColor = computed(() => RATING_COLOR[store.signal] || 'var(--text-dim)')
</script>

<template>
  <div class="stats-bar">
    <div class="stat"><span class="label">LLM 调用</span><span class="val">{{ store.stats.llm_calls }}</span></div>
    <div class="stat"><span class="label">工具调用</span><span class="val">{{ store.stats.tool_calls }}</span></div>
    <div class="stat"><span class="label">Tokens</span><span class="val">{{ tokIn }}↑ / {{ tokOut }}↓</span></div>
    <div v-if="cost" class="stat"><span class="label">≈ 成本</span><span class="val cost">{{ cost }}</span></div>
    <div class="stat"><span class="label">耗时</span><span class="val">⏱ {{ mmss }}</span></div>
    <div class="stat" v-if="store.signal">
      <span class="label">最终评级</span>
      <span class="val signal" :style="{ color: signalColor }">{{ store.signal }}</span>
    </div>
    <div class="stat" v-if="store.error"><span class="val" style="color: var(--red)">⚠ {{ store.error }}</span></div>
    <div class="stat conn" :class="{ ok: store.connected }">
      <span class="dot" />{{ store.connected ? '已连接' : '断开' }}
    </div>
  </div>
</template>

<style scoped>
.stats-bar { display: flex; align-items: center; gap: 18px; padding: 8px 16px; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; flex-wrap: wrap; }
.stat { display: flex; flex-direction: column; gap: 2px; }
.stat .label { font-size: 10px; color: var(--text-dim); text-transform: uppercase; letter-spacing: 0.5px; }
.stat .val { font-size: 14px; font-weight: 600; }
.stat .val.cost { color: var(--amber); }
.stat .val.signal { font-size: 16px; }
.stat.conn { margin-left: auto; flex-direction: row; align-items: center; gap: 6px; font-size: 12px; color: var(--text-dim); }
.stat.conn .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--red); }
.stat.conn.ok .dot { background: var(--green); }
</style>
