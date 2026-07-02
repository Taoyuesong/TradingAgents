// Global WebSocket composable: connect to the active run's event stream and
// feed the Pinia store. Instantiated ONCE in App.vue so the connection
// survives navigation (e.g. LiveRun → History → back) — the run keeps
// streaming in the background and the store stays populated.
import { computed, watch } from 'vue'
import { useWebSocket } from '@vueuse/core'
import { useRunStore } from '@/stores/run'
import type { StreamEvent } from '@/api'

export function useRunStream() {
  const store = useRunStore()

  const url = computed(() =>
    store.runId
      ? `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/runs/${store.runId}/stream`
      : '',
  )

  const { open, close, status } = useWebSocket(url, {
    immediate: false,
    autoReconnect: { retries: 5, delay: 2000 },
    heartbeat: { message: 'ping', interval: 15000, pongTimeout: 30000 },
    onConnected: () => { store.connected = true },
    onDisconnected: () => { store.connected = false },
    onMessage: (_ws, ev) => {
      try {
        store.applyEvent(JSON.parse(ev.data) as StreamEvent)
      } catch {
        // ignore non-JSON (heartbeat pong etc.)
      }
    },
  })

  // Connect when a runId is set; disconnect when cleared.
  watch(
    () => store.runId,
    (id, old) => {
      if (id) open()
      else if (old) close()
    },
  )

  return { status }
}
