<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRunStore } from '@/stores/run'
import { useRunStream } from '@/composables/useRunWebSocket'
import { api } from '@/api'
import ErrorToast from '@/components/ErrorToast.vue'

// Global WebSocket: instantiated once, survives navigation. The active run
// keeps streaming into the store even while the user browses History/Memory.
useRunStream()
const store = useRunStore()
const activeRunLink = computed(() =>
  store.runId && store.runId !== 'replay' ? `/run/${store.runId}` : null,
)

// Fetch server defaults (provider/models + pricing) once for the whole app.
onMounted(async () => {
  try { const d = await api.defaults(); store.pricing = d.pricing || {} } catch { /* ignore */ }
})
</script>

<template>
  <div class="app-shell">
    <header class="app-header">
      <div class="brand">TradingAgents <span class="dim">· 多智能体交易分析</span></div>
      <nav>
        <router-link v-if="activeRunLink" :to="activeRunLink" class="active-run">
          {{ store.done ? '查看运行' : '返回运行' }}
        </router-link>
        <router-link to="/run/new">启动分析</router-link>
        <router-link to="/history">历史</router-link>
        <router-link to="/memory">记忆</router-link>
      </nav>
    </header>
    <main class="app-main">
      <router-view />
    </main>
    <ErrorToast />
  </div>
</template>

<style scoped>
.active-run { color: var(--amber) !important; font-weight: 600; }
</style>
