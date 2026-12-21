<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message, sessionEnded } from '../account'
import PortalIcon from '../components/PortalIcon.vue'
import {
  INTERVIEW_DIFFICULTY_LABELS,
  INTERVIEW_STATUS_LABELS,
  formatDurationText,
  formatShanghaiTime,
  formatTotalHours,
  listInterviewHistory,
  score100Level,
  type InterviewHistoryPage,
  type InterviewStatus,
} from '../interview'
import '../styles/interview.css'

const route = useRoute()
const router = useRouter()

const data = ref<InterviewHistoryPage | null>(null)
const loading = ref(true)
const error = ref('')
const statusFilter = ref<InterviewStatus | ''>('')
const page = ref(1)
const pageSize = 10

let controller: AbortController | undefined

async function loadHistory() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  error.value = ''
  try {
    data.value = await listInterviewHistory(
      { status: statusFilter.value, page: page.value, page_size: pageSize },
      current.signal,
    )
  } catch (cause) {
    if (sessionEnded(cause)) {
      await router.replace({ path: '/login', query: { redirect: route.fullPath } })
      return
    }
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}

watch(statusFilter, () => {
  page.value = 1
  void loadHistory()
})

watch(page, () => {
  void loadHistory()
}, { immediate: true })

onUnmounted(() => controller?.abort())

const totalPages = () => Math.max(1, Math.ceil((data.value?.total ?? 0) / pageSize))
</script>

<template>
  <div class="iv-page">
    <section class="iv-banner">
      <div class="wrap">
        <div>
          <nav aria-label="面包屑">
            <RouterLink to="/home">首页</RouterLink>
            <span>/</span>
            <RouterLink to="/interview">AI 面试</RouterLink>
            <span>/</span>
            <span>面试记录</span>
          </nav>
          <h1>面试记录</h1>
          <p>查看历史面试成绩、评估报告与成长趋势</p>
        </div>
        <RouterLink to="/interview/config" class="iv-banner-action">
          <PortalIcon name="chat" />发起新面试
        </RouterLink>
      </div>
    </section>

    <div class="wrap iv-history-wrap">
      <div v-if="data" class="iv-stats-grid">
        <div class="iv-stat-card">
          <div class="iv-stat-num primary">{{ data.stats.total_count }}</div>
          <div class="iv-stat-label">完成面试次数</div>
        </div>
        <div class="iv-stat-card">
          <div class="iv-stat-num green">{{ data.stats.avg_score !== null ? data.stats.avg_score : '--' }}</div>
          <div class="iv-stat-label">平均分数</div>
        </div>
        <div class="iv-stat-card">
          <div class="iv-stat-num orange">{{ data.stats.best_score !== null ? data.stats.best_score : '--' }}</div>
          <div class="iv-stat-label">最高分数</div>
        </div>
        <div class="iv-stat-card">
          <div class="iv-stat-num">{{ formatTotalHours(data.stats.total_duration_seconds) }}</div>
          <div class="iv-stat-label">累计时长</div>
        </div>
      </div>

      <div class="iv-filter-row">
        <label for="iv-status-filter" style="font-size: 14px; color: var(--muted);">状态筛选：</label>
        <select id="iv-status-filter" v-model="statusFilter">
          <option value="">全部记录</option>
          <option value="completed">已完成</option>
          <option value="in_progress">进行中</option>
          <option value="abandoned">已放弃</option>
        </select>
      </div>

      <div v-if="error" class="iv-alert error" role="alert">
        <span>{{ error }}</span>
        <button type="button" class="iv-btn sm" @click="loadHistory">重试</button>
      </div>
      <div v-else-if="loading" class="iv-alert info" role="status">正在加载面试记录…</div>

      <div v-else-if="!data?.items.length" class="iv-empty">
        <PortalIcon name="chat" style="font-size: 40px; color: var(--accent);" />
        <h3>暂无面试记录</h3>
        <p>完成一次 AI 模拟面试后，这里将展示你的得分、用时与评估报告入口。</p>
        <RouterLink to="/interview/config" class="iv-btn primary">开始 AI 面试</RouterLink>
      </div>

      <template v-else>
        <div class="iv-history-list">
          <article v-for="item in data.items" :key="item.id" class="iv-history-card">
            <div
              class="iv-history-score"
              :class="item.status === 'completed' && item.total_score !== null ? score100Level(item.total_score) : 'pending'"
            >
              <template v-if="item.status === 'completed' && item.total_score !== null">
                <strong>{{ item.total_score }}</strong>
                <small>分</small>
              </template>
              <template v-else>
                <span>{{ INTERVIEW_STATUS_LABELS[item.status] }}</span>
              </template>
            </div>

            <div class="iv-history-info">
              <div class="iv-history-title">
                <span>{{ item.subject_name_snapshot }}模拟面试</span>
                <span class="iv-status-tag" :class="item.status">{{ INTERVIEW_STATUS_LABELS[item.status] }}</span>
              </div>
              <div class="iv-history-meta">
                <span>{{ formatShanghaiTime(item.started_at) }}</span>
                <span>{{ formatDurationText(item.elapsed_seconds) }}</span>
                <span>{{ item.answered_count }}/{{ item.question_count }} 题</span>
                <span>{{ INTERVIEW_DIFFICULTY_LABELS[item.difficulty] }}难度</span>
              </div>
            </div>

            <div class="iv-actions">
              <RouterLink
                v-if="item.status === 'completed'"
                :to="`/interview/report/${item.id}`"
                class="iv-btn primary sm"
              >
                查看报告
              </RouterLink>
              <RouterLink
                v-else-if="item.status === 'in_progress'"
                :to="`/interview/session/${item.id}`"
                class="iv-btn primary sm"
              >
                继续面试
              </RouterLink>
              <RouterLink
                :to="{
                  path: '/interview/config',
                  query: {
                    subject_id: String(item.subject_id),
                    difficulty: item.difficulty,
                    question_count: String(item.requested_count),
                  },
                }"
                class="iv-btn sm"
              >
                再来一次
              </RouterLink>
            </div>
          </article>
        </div>

        <div v-if="data.total > pageSize" class="iv-pager">
          <button type="button" class="iv-btn sm" :disabled="page <= 1" @click="page -= 1">上一页</button>
          <span style="font-size: 14px; color: var(--muted);">第 {{ page }} / {{ totalPages() }} 页（共 {{ data.total }} 条）</span>
          <button type="button" class="iv-btn sm" :disabled="page >= totalPages()" @click="page += 1">下一页</button>
        </div>
      </template>
    </div>
  </div>
</template>
