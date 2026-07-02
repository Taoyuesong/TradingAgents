import { createApp } from 'vue'
import { createPinia } from 'pinia'
import router from './router'
import App from './App.vue'
import { useRunStore } from './stores/run'
import './styles.css'

const app = createApp(App)
const pinia = createPinia()
app.use(pinia).use(router)
app.mount('#app')

// Dev hook: ?dev=1 exposes the run store on window so automated tests can
// dispatch synthetic StreamEvents to verify rendering without a live LLM.
if (location.search.includes('dev=1')) {
  // @ts-ignore — intentional dev escape hatch
  window.__runStore = useRunStore(pinia)
}


