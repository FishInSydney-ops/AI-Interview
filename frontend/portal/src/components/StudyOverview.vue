<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useAccount } from '../account'
import { accountLinks } from '../navigation'
import { getStudentStatistics, type StudentStatistics } from '../practice'
import PortalIcon from './PortalIcon.vue'

const account = useAccount()
const stats = ref<StudentStatistics | null>(null)
let controller: AbortController | undefined

async function loadStats() {
  controller?.abort()
  if (!account.student) {
    stats.value = null
    return
  }
  const current = new AbortController()
  controller = current
  try {
    stats.value = await getStudentStatistics(current.signal)
  } catch {
    if (!current.signal.aborted) stats.value = null
  }
}

watch(() => account.student?.id, () => {
  void loadStats()
}, { immediate: true })
onUnmounted(() => controller?.abort())

const items = computed(() => {
  const s = stats.value
  return [
    { label: '学习天数', value: s ? String(s.learning_days) : '—' },
    { label: '正确率', value: s && s.accuracy !== null ? `${Math.round(s.accuracy * 100)}%` : '—' },
    { label: '总练习数', value: s ? String(s.completed_practice_count) : '—' },
    { label: '今日已刷', value: s ? String(s.today_answered_count) : '—' },
  ]
})
</script>

<template>
  <section class="study wrap" aria-labelledby="study-title">
    <div class="study-intro">
      <h2 id="study-title">继续学习</h2>
      <p>选择学习路线，按阶段安排下一步的学习内容。</p>
      <RouterLink to="/routes" class="button primary">浏览学习路线 <PortalIcon name="arrow" /></RouterLink>
    </div>
    <div class="study-detail">
      <div class="study-head">
        <h3><PortalIcon name="chart" />学习统计</h3>
        <nav aria-label="个人学习"><RouterLink v-for="item in accountLinks" :key="item.to" :to="item.to">{{ item.label }}</RouterLink></nav>
      </div>
      <dl>
        <div v-for="item in items" :key="item.label">
          <dt>{{ item.label }}</dt><dd :aria-label="item.value === '—' ? '暂无数据' : undefined">{{ item.value }}</dd>
        </div>
      </dl>
    </div>
  </section>
</template>

<style scoped>
.study { display: grid; grid-template-columns: 0.95fr 1.45fr; gap: 28px; align-items: center; padding-block: 42px; }
.study-intro p { color: var(--muted); font-size: 14px; margin: 10px 0 18px; }
.study-detail {
  background: var(--surface);
  border-radius: var(--radius);
  border: 1px solid var(--line);
  overflow: hidden;
}
.study-head {
  display: flex;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  padding: 14px 20px;
  background: var(--surface-subtle);
  border-bottom: 1px solid var(--line-soft);
}
h2, h3 { margin: 0; color: var(--ink); }
h2 { font-size: 22px; font-weight: 700; }
h3 { display: flex; align-items: center; font-size: 15px; font-weight: 650; gap: 8px; }
h3 svg { color: var(--accent); }
nav { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; color: var(--accent); font-size: 13px; font-weight: 500; }
nav a:hover { text-decoration: underline; }
dl {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin: 0;
}
dl div {
  display: flex;
  flex-direction: column-reverse;
  padding: 18px 20px;
  min-width: 0;
}
dl div + div { border-left: 1px solid var(--line-soft); }
dt { font-size: 12px; color: var(--muted); }
dd {
  font: 700 24px/1.2 ui-monospace, SFMono-Regular, Menlo, sans-serif;
  color: var(--ink);
  margin: 0 0 6px;
  font-variant-numeric: tabular-nums;
}
@media(max-width: 850px) {
  .study { grid-template-columns: 1fr; gap: 18px; padding-block: 30px; }
  dl { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  dl div:nth-child(3) { border-left: none; }
  dl div:nth-child(n+3) { border-top: 1px solid var(--line-soft); }
  dl div { padding: 14px 16px; }
}
</style>
