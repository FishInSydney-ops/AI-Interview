<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import type { HomeData } from '../api'

const props = defineProps<{ data?: HomeData }>()
const metrics = [
  ['subject_count', '学科方向'],
  ['stage_count', '学习阶段'],
  ['question_count', '上架练习题'],
  ['interview_question_count', '上架面试题'],
] as const
const progress = ref(1)
let frame: number | undefined

function stop() {
  if (frame !== undefined) cancelAnimationFrame(frame)
}
watch(() => props.data, data => {
  stop()
  progress.value = 1
  if (!data || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const start = performance.now()
  progress.value = 0
  function tick(now: number) {
    const t = Math.min(1, Math.max(0, (now - start) / 720))
    progress.value = 1 - (1 - t) ** 3
    if (t < 1) frame = requestAnimationFrame(tick)
  }
  frame = requestAnimationFrame(tick)
})
onUnmounted(stop)
</script>

<template>
  <dl aria-label="平台公开数据">
    <div v-for="[key, label] in metrics" :key="key">
      <dt>{{ label }}</dt>
      <dd>
        <span aria-hidden="true">{{ data ? Math.round(data[key] * progress).toLocaleString('zh-CN') : '—' }}</span>
        <span class="sr-only">{{ data?.[key] ?? '暂无数据' }}</span>
      </dd>
    </div>
  </dl>
</template>

<style scoped>
dl { display: flex; margin: 40px 0 0; width: min(100%, 498px); }
dl div { display: flex; flex-direction: column-reverse; position: relative; flex: 1; align-items: center; }
dl div:first-child { flex: .76; padding-right: 7%; }
dl div + div::before { content: ''; height: 55%; width: 1px; background: #ffffff4d; position: absolute; left: 0; top: 26%; }
dt { font-size: 14px; color: #f0f1ff; }
dd { font: 650 32px/1.25 -apple-system, 'Segoe UI', sans-serif; margin: 0 0 4px; font-variant-numeric: tabular-nums; }
.sr-only { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
@media(max-width: 820px) {
  dl { margin: 26px auto 0; }
  dl div:first-child { padding-right: 0; flex: 1; }
  dd { font-size: 25px; }
  dt { font-size: 12px; }
}
</style>
