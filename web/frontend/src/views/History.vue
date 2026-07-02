<script setup lang="ts">
// History browser (Focus 4): list past runs, click to replay in the same UI.
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, type HistoryRun } from '@/api'

const router = useRouter()
const runs = ref<HistoryRun[]>([])
const loading = ref(true)
const err = ref<string | null>(null)

onMounted(async () => {
  try { runs.value = await api.runs() }
  catch (e: any) { err.value = String(e.message || e) }
  finally { loading.value = false }
})

const KIND_LABEL: Record<string, string> = { single: '单股', sector: '板块' }

function replay(r: HistoryRun) {
  router.push({ name: 'replay', query: { state: r.state_path, kind: r.kind } })
}
</script>

<template>
  <div class="wrap">
    <h2>历史运行</h2>
    <p class="hint">来自 ~/.tradingagents/logs 的持久化运行记录。点击行可回放完整报告与辩论。</p>
    <div v-if="loading" class="empty">加载中…</div>
    <div v-else-if="err" class="empty">⚠ {{ err }}</div>
    <table v-else>
      <thead><tr><th>类型</th><th>标的</th><th>日期</th><th>评级/配置</th><th></th></tr></thead>
      <tbody>
        <tr v-for="r in runs" :key="r.state_path" class="row" @click="replay(r)">
          <td><span class="kind" :class="r.kind">{{ KIND_LABEL[r.kind] || r.kind }}</span></td>
          <td class="mono">{{ r.name }}</td>
          <td>{{ r.trade_date }}</td>
          <td>{{ r.signal || r.allocation || '—' }}</td>
          <td class="action">回放 →</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.wrap { max-width: 900px; margin: 24px auto; padding: 0 20px; }
h2 { font-size: 20px; margin: 0 0 4px; }
.hint { color: var(--text-dim); font-size: 13px; margin: 0 0 16px; }
table { width: 100%; border-collapse: collapse; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
th, td { padding: 9px 14px; text-align: left; font-size: 13px; border-bottom: 1px solid var(--border); }
th { background: var(--bg-elev2); color: var(--text-dim); font-weight: 600; font-size: 12px; text-transform: uppercase; }
tr.row { cursor: pointer; }
tr.row:hover { background: var(--bg-elev2); }
.kind { padding: 2px 8px; border-radius: 10px; font-size: 11px; }
.kind.single { background: rgba(78,161,255,0.2); color: var(--accent); }
.kind.sector { background: rgba(245,166,35,0.2); color: var(--amber); }
.mono { font-family: ui-monospace, monospace; }
.action { color: var(--accent); font-size: 12px; text-align: right; }
.empty { color: var(--text-dim); padding: 24px; text-align: center; }
</style>
