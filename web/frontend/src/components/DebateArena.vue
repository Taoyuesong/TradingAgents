<script setup lang="ts">
// Debate arena (Focus ③): research (Bull/Bear/Judge) + risk
// (Aggressive/Conservative/Neutral/PM) transcripts, fed by the store's
// delta-diffed debate turn arrays. Each turn is one speaker's incremental
// contribution — no flicker even though the backend re-sends full history.
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'
import { useRunStore } from '@/stores/run'

const md = new MarkdownIt({ breaks: true, linkify: true })
const store = useRunStore()

interface SpeakerStyle { color: string; bg: string; label: string; align: 'l' | 'r' }

const SPEAKERS: Record<string, SpeakerStyle> = {
  'Bull Researcher':       { color: '#4caf50', bg: 'rgba(76,175,80,0.12)',  label: '多头 Bull',   align: 'l' },
  'Bear Researcher':       { color: '#e5534b', bg: 'rgba(229,83,75,0.12)',  label: '空头 Bear',   align: 'r' },
  'Research Manager':      { color: '#4ea1ff', bg: 'rgba(78,161,255,0.14)', label: '研究经理 裁决', align: 'l' },
  'Aggressive Analyst':    { color: '#ff7043', bg: 'rgba(255,112,67,0.14)', label: '激进派',     align: 'l' },
  'Conservative Analyst':  { color: '#42a5f5', bg: 'rgba(66,165,245,0.14)', label: '保守派',     align: 'r' },
  'Neutral Analyst':       { color: '#9e9e9e', bg: 'rgba(158,158,158,0.14)', label: '中立派',     align: 'l' },
  'Portfolio Manager':     { color: '#ffc107', bg: 'rgba(255,193,7,0.16)',  label: '组合经理 裁决', align: 'l' },
}

function style(speaker: string): SpeakerStyle {
  return SPEAKERS[speaker] || { color: '#888', bg: 'rgba(136,136,136,0.1)', label: speaker, align: 'l' }
}

const researchTurns = computed(() => store.investmentDebate)
const riskTurns = computed(() => store.riskDebate)

// A "round" = one bull + one bear exchange in research; in risk, one of each
// speaker. Approximate via turn count.
const researchRoundCount = computed(() => Math.ceil(researchTurns.value.length / 2))
const riskRoundCount = computed(() => riskTurns.value.length)

function render(content: string) { return md.render(content) }
</script>

<template>
  <div class="arena">
    <div class="col">
      <div class="col-head">
        <span class="title">研究辩论</span>
        <span class="rounds">Bull vs Bear · {{ researchRoundCount }} 轮</span>
      </div>
      <div class="turns">
        <div v-if="!researchTurns.length" class="empty">等待 Bull/Bear 研究员发言…</div>
        <div
          v-for="(t, i) in researchTurns"
          :key="'r'+i"
          class="turn"
          :class="style(t.speaker).align === 'r' ? 'right' : 'left'"
        >
          <div class="bubble" :style="{ background: style(t.speaker).bg, borderColor: style(t.speaker).color }">
            <div class="speaker" :style="{ color: style(t.speaker).color }">{{ style(t.speaker).label }}</div>
            <div class="content markdown" v-html="render(t.content)" />
          </div>
        </div>
      </div>
    </div>

    <div class="divider" />

    <div class="col">
      <div class="col-head">
        <span class="title">风险辩论</span>
        <span class="rounds">激进/保守/中立 · {{ riskRoundCount }} 条</span>
      </div>
      <div class="turns">
        <div v-if="!riskTurns.length" class="empty">等待风险分析师发言…</div>
        <div
          v-for="(t, i) in riskTurns"
          :key="'k'+i"
          class="turn"
          :class="style(t.speaker).align === 'r' ? 'right' : 'left'"
        >
          <div class="bubble" :style="{ background: style(t.speaker).bg, borderColor: style(t.speaker).color }">
            <div class="speaker" :style="{ color: style(t.speaker).color }">{{ style(t.speaker).label }}</div>
            <div class="content markdown" v-html="render(t.content)" />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.arena { display: flex; height: 100%; gap: 0; background: var(--bg-elev); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.col { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.divider { width: 1px; background: var(--border); flex: 0 0 1px; }
.col-head { display: flex; align-items: baseline; gap: 10px; padding: 8px 14px; border-bottom: 1px solid var(--border); background: var(--bg-elev2); }
.col-head .title { font-weight: 700; font-size: 13px; }
.col-head .rounds { color: var(--text-dim); font-size: 11px; }
.turns { flex: 1; overflow-y: auto; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.turn { display: flex; }
.turn.left { justify-content: flex-start; }
.turn.right { justify-content: flex-end; }
.bubble { max-width: 88%; padding: 8px 12px; border-radius: 10px; border-left: 3px solid; }
.turn.right .bubble { border-left: 0; border-right: 3px solid; }
.speaker { font-size: 11px; font-weight: 700; margin-bottom: 4px; }
.content { font-size: 12px; line-height: 1.55; }
.content :deep(p) { margin: 2px 0; }
.content :deep(strong) { color: var(--text); }
.content :deep(h1),.content :deep(h2),.content :deep(h3){font-size:13px;margin:4px 0;}
.empty { color: var(--text-dim); font-size: 12px; text-align: center; padding: 20px; margin: auto; }
</style>
