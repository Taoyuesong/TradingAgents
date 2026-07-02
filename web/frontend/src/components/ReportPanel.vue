<script setup lang="ts">
// Streaming report panel: tabs per report section, markdown-rendered.
// Updates live as report_section events arrive in the store.
import { computed, ref, watch } from 'vue'
import MarkdownIt from 'markdown-it'
import { useRunStore } from '@/stores/run'

const md = new MarkdownIt({ html: false, breaks: true, linkify: true })
const store = useRunStore()

const sections = computed(() =>
  Object.keys(store.reportSections).filter((s) => store.reportSections[s]),
)
const active = ref<string>('')
watch(
  () => store.activeSection,
  (s) => { if (s) active.value = s },
  { immediate: true },
)
// Fall back to first available section when active has no content.
watch(sections, (ss) => { if (ss.length && !ss.includes(active.value)) active.value = ss[0] })

const rendered = computed(() => {
  const content = store.reportSections[active.value] || ''
  return md.render(content)
})
</script>

<template>
  <div class="report-wrap">
    <div class="tabs">
      <button
        v-for="s in sections"
        :key="s"
        class="tab"
        :class="{ active: s === active }"
        @click="active = s"
      >
        {{ store.sectionLabel(s) || s }}
      </button>
      <span v-if="!sections.length" class="empty">等待报告生成…</span>
    </div>
    <div class="report-body">
      <div class="markdown" v-html="rendered" />
    </div>
  </div>
</template>

<style scoped>
.report-wrap { display: flex; flex-direction: column; height: 100%; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.tabs { display: flex; flex-wrap: wrap; gap: 2px; padding: 6px; border-bottom: 1px solid var(--border); background: var(--bg-elev2); }
.tab { background: transparent; border: 0; color: var(--text-dim); padding: 6px 12px; border-radius: 6px; cursor: pointer; font-size: 12px; }
.tab.active { background: var(--bg); color: var(--text); }
.empty { color: var(--text-dim); padding: 6px 12px; font-size: 12px; }
.report-body { flex: 1; overflow: auto; padding: 14px 16px; }
.markdown { font-size: 13px; line-height: 1.6; }
.markdown :deep(h1), .markdown :deep(h2), .markdown :deep(h3) { color: var(--text); margin: 12px 0 6px; }
.markdown :deep(h3) { font-size: 14px; }
.markdown :deep(table) { border-collapse: collapse; width: 100%; margin: 8px 0; font-size: 12px; }
.markdown :deep(th), .markdown :deep(td) { border: 1px solid var(--border); padding: 4px 8px; text-align: left; }
.markdown :deep(th) { background: var(--bg-elev2); }
.markdown :deep(code) { background: var(--bg-elev2); padding: 1px 4px; border-radius: 3px; }
.markdown :deep(strong) { color: var(--accent); }
</style>
