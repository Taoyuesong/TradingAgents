<script setup lang="ts">
// Global error toast: surfaces store.error (e.g. "data source unreachable")
// as a dismissible notification. Auto-dismisses after 8s.
import { watch } from 'vue'
import { useRunStore } from '@/stores/run'

const store = useRunStore()

watch(
  () => store.error,
  (err) => {
    if (!err) return
    const id = setTimeout(() => { store.error = null }, 8000)
    // clear timer if error changes again
    watch(() => store.error, () => clearTimeout(id), { once: true })
  },
)
</script>

<template>
  <Transition name="toast">
    <div v-if="store.error" class="toast" @click="store.error = null">
      <span class="icon">⚠</span>
      <span class="msg">{{ store.error }}</span>
      <span class="hint">点击关闭</span>
    </div>
  </Transition>
</template>

<style scoped>
.toast {
  position: fixed; bottom: 20px; right: 20px; z-index: 1000;
  background: var(--bg-elev2); border: 1px solid var(--red); border-left: 4px solid var(--red);
  color: var(--text); padding: 12px 16px; border-radius: 10px;
  max-width: 440px; box-shadow: 0 8px 24px rgba(0,0,0,0.4);
  display: flex; align-items: center; gap: 10px; cursor: pointer; font-size: 13px;
}
.icon { color: var(--red); font-size: 16px; }
.msg { flex: 1; line-height: 1.4; }
.hint { color: var(--text-dim); font-size: 11px; white-space: nowrap; }
.toast-enter-active, .toast-leave-active { transition: all 0.3s ease; }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(10px); }
</style>
