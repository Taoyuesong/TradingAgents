<script setup lang="ts">
// Launcher form: single-stock or sector scan, then jump to the live view.
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, type Defaults, type ProviderOption, type ModelOption } from '@/api'
import { useRunStore } from '@/stores/run'

const router = useRouter()
const store = useRunStore()

const mode = ref<'single' | 'sector'>('single')

// Single-stock fields
const ticker = ref('NVDA')
const tradeDate = ref(new Date().toISOString().slice(0, 10))
const analysts = ref<string[]>(['market', 'social', 'news', 'fundamentals'])
const debateRounds = ref(1)
const outputLanguage = ref('Chinese')

// Provider / model (single-stock only — sector uses server default)
const provider = ref('')
const deepModel = ref('')
const quickModel = ref('')
const providers = ref<ProviderOption[]>([])
const deepModels = ref<ModelOption[]>([])
const quickModels = ref<ModelOption[]>([])

// Sector fields
const board = ref('半导体')
const region = ref('CN')
const classification = ref('industry')
const topN = ref(3)
const runDeep = ref(true)

const defaults = ref<Defaults | null>(null)
const submitting = ref(false)
const err = ref<string | null>(null)

const ANALYST_OPTIONS = [
  { key: 'market', label: '市场分析' },
  { key: 'social', label: '情绪分析' },
  { key: 'news', label: '新闻分析' },
  { key: 'fundamentals', label: '基本面' },
]

async function loadModels(p: string) {
  if (!p) return
  try {
    const [d, q] = await Promise.all([api.models(p, 'deep'), api.models(p, 'quick')])
    deepModels.value = d
    quickModels.value = q
    if (!deepModel.value && d.length) deepModel.value = d[0].value
    if (!quickModel.value && q.length) quickModel.value = q[0].value
  } catch { /* ignore */ }
}
watch(provider, (p) => { deepModel.value = ''; quickModel.value = ''; loadModels(p) })

onMounted(async () => {
  try {
    const [d, ps] = await Promise.all([api.defaults(), api.providers()])
    defaults.value = d
    providers.value = ps
    if (d) {
      provider.value = d.llm_provider
      deepModel.value = d.deep_think_llm
      quickModel.value = d.quick_think_llm
      outputLanguage.value = d.output_language || 'Chinese'
      // Populate model lists for the default provider (without resetting selections).
      const [dm, qm] = await Promise.all([api.models(d.llm_provider, 'deep'), api.models(d.llm_provider, 'quick')])
      deepModels.value = dm
      quickModels.value = qm
    }
  } catch { /* ignore */ }
})

function toggleAnalyst(k: string) {
  if (analysts.value.includes(k)) analysts.value = analysts.value.filter((a) => a !== k)
  else analysts.value = [...analysts.value, k]
}

async function submit() {
  submitting.value = true
  err.value = null
  try {
    store.reset()
    if (mode.value === 'sector') {
      if (!board.value || !tradeDate.value) { err.value = '请填写板块名称和日期'; submitting.value = false; return }
      store.kind = 'sector'
      const r = await api.startSector({
        board: board.value, trade_date: tradeDate.value, region: region.value,
        classification: classification.value, top_n: topN.value, run_deep: runDeep.value,
      })
      store.runId = r.run_id   // triggers the global WS connection
      router.push(`/run/${r.run_id}`)
    } else {
      if (!ticker.value || !tradeDate.value || !analysts.value.length) {
        err.value = '请填写股票代码、日期并至少选择一个分析师'; submitting.value = false; return
      }
      store.kind = 'single'
      const r = await api.startSingle({
        ticker: ticker.value.toUpperCase(), trade_date: tradeDate.value,
        selected_analysts: analysts.value, max_debate_rounds: debateRounds.value,
        output_language: outputLanguage.value,
        llm_provider: provider.value || undefined,
        deep_think_llm: deepModel.value || undefined,
        quick_think_llm: quickModel.value || undefined,
      })
      store.runId = r.run_id   // triggers the global WS connection
      router.push(`/run/${r.run_id}`)
    }
  } catch (e: any) {
    err.value = String(e.message || e)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="launcher">
    <div class="mode-toggle">
      <button :class="{ on: mode === 'single' }" @click="mode = 'single'">单股分析</button>
      <button :class="{ on: mode === 'sector' }" @click="mode = 'sector'">板块扫描</button>
    </div>

    <template v-if="mode === 'single'">
      <div class="field"><label>股票代码</label><input v-model="ticker" placeholder="如 NVDA / 600519.SS" /></div>
      <div class="field"><label>分析日期</label><input v-model="tradeDate" type="date" /></div>
      <div class="field">
        <label>分析师团队</label>
        <div class="chips">
          <button v-for="a in ANALYST_OPTIONS" :key="a.key" class="chip" :class="{ on: analysts.includes(a.key) }" @click="toggleAnalyst(a.key)">{{ a.label }}</button>
        </div>
      </div>
      <div class="row">
        <div class="field">
          <label>辩论轮数</label>
          <input v-model.number="debateRounds" type="number" min="1" max="3" />
        </div>
        <div class="field">
          <label>输出语言</label>
          <select v-model="outputLanguage"><option>Chinese</option><option>English</option></select>
        </div>
      </div>

      <div class="field">
        <label>LLM Provider</label>
        <select v-model="provider">
          <option v-for="p in providers" :key="p.key" :value="p.key">{{ p.label }}</option>
        </select>
      </div>
      <div class="row">
        <div class="field">
          <label>深度模型 (Deep)</label>
          <select v-model="deepModel">
            <option v-for="m in deepModels" :key="m.value" :value="m.value">{{ m.label }}</option>
          </select>
        </div>
        <div class="field">
          <label>快速模型 (Quick)</label>
          <select v-model="quickModel">
            <option v-for="m in quickModels" :key="m.value" :value="m.value">{{ m.label }}</option>
          </select>
        </div>
      </div>
    </template>

    <template v-else>
      <div class="field"><label>板块名称</label><input v-model="board" placeholder="如 半导体 / 商业航天 / technology" /></div>
      <div class="field"><label>分析日期</label><input v-model="tradeDate" type="date" /></div>
      <div class="row">
        <div class="field"><label>区域</label><select v-model="region"><option value="CN">CN (A股)</option><option value="US">US (美股)</option></select></div>
        <div class="field"><label>分类</label><select v-model="classification"><option value="industry">行业板块</option><option value="concept">概念板块</option></select></div>
      </div>
      <div class="row">
        <div class="field"><label>深度分析数量</label><input v-model.number="topN" type="number" min="1" max="5" /></div>
        <div class="field"><label>逐股深度</label><label class="switch"><input type="checkbox" v-model="runDeep" /><span>{{ runDeep ? '是' : '否' }}</span></label></div>
      </div>
    </template>

    <div v-if="defaults" class="provider-note">
      Provider: <b>{{ defaults.llm_provider }}</b> · {{ defaults.deep_think_llm }}
      <span class="dim">（密钥由服务端 .env 管理）</span>
    </div>
    <div v-if="err" class="err">⚠ {{ err }}</div>
    <button class="submit" :disabled="submitting" @click="submit">
      {{ submitting ? '提交中…' : (mode === 'sector' ? '开始扫描 →' : '开始分析 →') }}
    </button>
  </div>
</template>

<style scoped>
.launcher { max-width: 560px; margin: 32px auto; padding: 24px 32px; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 14px; }
.mode-toggle { display: flex; gap: 4px; margin-bottom: 20px; background: var(--bg); border-radius: 10px; padding: 4px; }
.mode-toggle button { flex: 1; background: transparent; border: 0; color: var(--text-dim); padding: 9px; border-radius: 7px; cursor: pointer; font-size: 14px; font-weight: 600; }
.mode-toggle button.on { background: var(--accent); color: #fff; }
.field { margin-bottom: 16px; display: flex; flex-direction: column; gap: 6px; }
.field label { font-size: 12px; color: var(--text-dim); }
.field input, .field select { background: var(--bg); border: 1px solid var(--border); color: var(--text); padding: 9px 12px; border-radius: 8px; font-size: 14px; }
.row { display: flex; gap: 16px; }
.row .field { flex: 1; }
.chips { display: flex; gap: 8px; flex-wrap: wrap; }
.chip { background: var(--bg); border: 1px solid var(--border); color: var(--text-dim); padding: 7px 14px; border-radius: 20px; cursor: pointer; font-size: 13px; }
.chip.on { background: var(--accent); color: #fff; border-color: var(--accent); }
.switch { display: flex; align-items: center; gap: 8px; font-size: 14px; color: var(--text); }
.provider-note { font-size: 12px; color: var(--text-dim); margin: 8px 0 16px; padding: 8px 12px; background: var(--bg); border-radius: 8px; }
.provider-note .dim { color: var(--text-dim); }
.err { color: var(--red); font-size: 13px; margin-bottom: 12px; }
.submit { width: 100%; background: var(--accent); color: #fff; border: 0; padding: 12px; border-radius: 10px; font-size: 15px; font-weight: 600; cursor: pointer; }
.submit:disabled { opacity: 0.6; cursor: default; }
</style>
