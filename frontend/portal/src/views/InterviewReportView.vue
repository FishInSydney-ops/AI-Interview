<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message, sessionEnded } from '../account'
import PortalIcon from '../components/PortalIcon.vue'
import {
  INTERVIEW_DIFFICULTY_LABELS,
  downloadInterviewReportPdf,
  formatDurationText,
  formatShanghaiTime,
  getInterviewReport,
  score100Level,
  scoreLevel,
  type InterviewReportResponse,
} from '../interview'
import '../styles/interview.css'

const route = useRoute()
const router = useRouter()

const sessionId = computed(() => Number(route.params.sessionId))
const data = ref<InterviewReportResponse | null>(null)
const loading = ref(true)
const error = ref('')
const downloading = ref(false)
const downloadError = ref('')

let controller: AbortController | undefined

const RING_CIRCUMFERENCE = 2 * Math.PI * 66

const totalScore = computed(() => data.value?.session.total_score ?? 0)
const scoreClass = computed(() => score100Level(totalScore.value))
const ringOffset = computed(() => RING_CIRCUMFERENCE * (1 - Math.max(0, Math.min(100, totalScore.value)) / 100))

const trendInfo = computed(() => {
  const trend = data.value?.trend
  if (!trend) return null
  if (trend.delta > 0) return { text: `↑ 较上次提升 ${trend.delta} 分`, cls: 'up' }
  if (trend.delta < 0) return { text: `↓ 较上次下降 ${Math.abs(trend.delta)} 分`, cls: 'down' }
  return { text: '→ 与上次持平', cls: 'same' }
})

const retryQuery = computed(() => {
  if (!data.value) return {}
  return {
    subject_id: String(data.value.session.subject_id),
    difficulty: data.value.session.difficulty,
    question_count: String(data.value.session.requested_count),
  }
})

async function loadReport() {
  if (!Number.isInteger(sessionId.value) || sessionId.value <= 0) {
    error.value = '无效的面试报告编号'
    loading.value = false
    return
  }
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  error.value = ''
  try {
    data.value = await getInterviewReport(sessionId.value, current.signal)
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

watch(sessionId, () => {
  void loadReport()
}, { immediate: true })

onUnmounted(() => controller?.abort())

async function handleDownloadPdf() {
  if (!data.value || downloading.value) return
  downloading.value = true
  downloadError.value = ''
  try {
    await downloadInterviewReportPdf(
      data.value.session.id,
      `ai-interview-report-${data.value.session.id}.pdf`,
    )
  } catch (cause) {
    downloadError.value = message(cause)
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <div class="iv-page">
    <section class="iv-banner">
      <div class="wrap">
        <div>
          <nav aria-label="面包屑">
            <RouterLink to="/home">首页</RouterLink>
            <span>/</span>
            <RouterLink to="/interview/history">面试记录</RouterLink>
            <span>/</span>
            <span>面试报告</span>
          </nav>
          <h1>AI 面试评估报告</h1>
          <p v-if="data">
            {{ data.session.subject_name_snapshot }} ·
            {{ INTERVIEW_DIFFICULTY_LABELS[data.session.difficulty] }}难度 ·
            {{ formatShanghaiTime(data.session.started_at) }}
          </p>
        </div>
        <button
          v-if="data"
          type="button"
          class="iv-banner-action"
          :disabled="downloading"
          @click="handleDownloadPdf"
        >
          <PortalIcon name="download" />{{ downloading ? '正在生成 PDF…' : '下载 PDF 报告' }}
        </button>
      </div>
    </section>

    <div class="iv-report-wrap">
      <div v-if="loading" class="iv-alert info" role="status">正在加载评估报告…</div>
      <div v-else-if="error" class="iv-alert error" role="alert">
        <span>{{ error }}</span>
        <RouterLink to="/interview/history" class="iv-btn sm">返回面试记录</RouterLink>
      </div>

      <template v-else-if="data">
        <div v-if="downloadError" class="iv-alert error" role="alert">{{ downloadError }}</div>

        <article class="iv-card">
          <div class="iv-report-head">
            <h2>综合评估概览</h2>
            <p>
              {{ data.session.subject_name_snapshot }} ·
              {{ INTERVIEW_DIFFICULTY_LABELS[data.session.difficulty] }}难度 ·
              {{ formatShanghaiTime(data.session.started_at) }}
            </p>
          </div>

          <div class="iv-score-section">
            <div class="iv-ring">
              <svg width="164" height="164" viewBox="0 0 164 164" aria-hidden="true">
                <circle class="iv-ring-bg" cx="82" cy="82" r="66" />
                <circle
                  class="iv-ring-fill"
                  :class="scoreClass"
                  cx="82"
                  cy="82"
                  r="66"
                  :stroke-dasharray="RING_CIRCUMFERENCE"
                  :stroke-dashoffset="ringOffset"
                />
              </svg>
              <div class="iv-ring-value">
                <span class="iv-ring-num">{{ totalScore }}</span>
                <span class="iv-ring-label">综合评分</span>
              </div>
            </div>

            <div class="iv-score-details">
              <div class="iv-detail-row">
                <span class="iv-detail-icon"><PortalIcon name="check" /></span>
                <div>
                  <h4>达标率（≥6 分）</h4>
                  <p>{{ data.session.accuracy_rate ?? 0 }}%</p>
                </div>
              </div>
              <div class="iv-detail-row">
                <span class="iv-detail-icon green"><PortalIcon name="clock" /></span>
                <div>
                  <h4>面试时长</h4>
                  <p>{{ formatDurationText(data.session.elapsed_seconds) }}</p>
                </div>
              </div>
              <div class="iv-detail-row">
                <span class="iv-detail-icon orange"><PortalIcon name="chart" /></span>
                <div>
                  <h4>答题数量</h4>
                  <p>{{ data.session.answered_count }} / {{ data.session.question_count }} 题</p>
                </div>
              </div>
              <div v-if="trendInfo" class="iv-detail-row">
                <span class="iv-detail-icon"><PortalIcon name="spark" /></span>
                <div>
                  <h4>相比上次</h4>
                  <p><span class="iv-trend" :class="trendInfo.cls">{{ trendInfo.text }}</span></p>
                </div>
              </div>
            </div>
          </div>

          <div class="iv-summary-box">{{ data.report.summary }}</div>

          <section class="iv-report-section">
            <h3><PortalIcon name="chart" />能力分析</h3>
            <div class="iv-dim-grid">
              <div v-for="dim in data.report.dimensions" :key="dim.name" class="iv-dim-card">
                <div class="iv-dim-score" :class="score100Level(dim.score)">{{ dim.score }}</div>
                <div class="iv-dim-name">{{ dim.name }}</div>
              </div>
            </div>
          </section>

          <div class="iv-analysis-grid">
            <section class="iv-analysis-box strengths">
              <h3>✓ 优点亮点</h3>
              <div class="iv-analysis-list">
                <div v-for="(item, idx) in data.report.strengths" :key="idx">• {{ item }}</div>
              </div>
            </section>
            <section class="iv-analysis-box weaknesses">
              <h3>✗ 待提升</h3>
              <div class="iv-analysis-list">
                <div v-for="(item, idx) in data.report.weaknesses" :key="idx">
                  <div><strong>{{ item.issue }}</strong></div>
                  <div class="iv-weak-advice">{{ item.advice }}</div>
                </div>
              </div>
            </section>
          </div>

          <section class="iv-suggestions">
            <h3>改进建议</h3>
            <ol>
              <li v-for="(item, idx) in data.report.suggestions" :key="idx">{{ item }}</li>
            </ol>
          </section>

          <div class="iv-improve-grid">
            <div class="iv-improve-card">
              <h4>推荐题目</h4>
              <p>{{ data.report.improvement_cards.questions }}</p>
            </div>
            <div class="iv-improve-card">
              <h4>推荐课程</h4>
              <p>{{ data.report.improvement_cards.courses }}</p>
            </div>
            <div class="iv-improve-card">
              <h4>推荐再次面试</h4>
              <p>{{ data.report.improvement_cards.retry }}</p>
            </div>
          </div>
        </article>

        <article v-if="data.items.length" class="iv-card">
          <div class="iv-report-section" style="margin-bottom: 0;">
            <h3><PortalIcon name="chat" />逐题 AI 统一评分与点评</h3>
            <div class="iv-qa-review-list">
              <section
                v-for="item in data.items"
                :key="item.question_order"
                class="iv-qa-review-card"
              >
                <div class="iv-qa-review-head">
                  <div>
                    <strong>第 {{ item.question_order }} 题</strong>
                    <span class="iv-qa-topic">{{ item.topic || '综合' }} · {{ INTERVIEW_DIFFICULTY_LABELS[item.difficulty] }}</span>
                  </div>
                  <span
                    v-if="item.ai_score !== null"
                    class="iv-qa-score"
                    :class="scoreLevel(item.ai_score)"
                  >
                    {{ item.ai_score }} / 10 分
                  </span>
                  <span v-else class="iv-qa-score pending">未作答</span>
                </div>
                <p v-if="item.prompt" class="iv-qa-prompt">{{ item.prompt }}</p>
                <p v-if="item.initial_answer" class="iv-qa-block">
                  <strong>初答：</strong>{{ item.initial_answer }}
                </p>
                <div
                  v-for="(fu, fidx) in item.followups"
                  :key="fidx"
                  class="iv-qa-followup"
                >
                  <p><strong>追问（第 {{ fidx + 1 }} 轮）：</strong>{{ fu.question }}</p>
                  <p v-if="fu.answer"><strong>追答（第 {{ fidx + 1 }} 轮）：</strong>{{ fu.answer }}</p>
                </div>
                <div v-if="item.ai_feedback" class="iv-qa-feedback">
                  <p><strong>AI 点评：</strong>{{ item.ai_feedback }}</p>
                  <p v-if="item.ai_key_points.length" class="iv-qa-points">
                    核心要点：{{ item.ai_key_points.join('、') }}
                  </p>
                </div>
              </section>
            </div>
          </div>
        </article>

        <div class="iv-report-actions">
          <RouterLink to="/interview/history" class="iv-btn">
            <PortalIcon name="history" />查看历史记录
          </RouterLink>
          <RouterLink :to="{ path: '/interview/config', query: retryQuery }" class="iv-btn primary">
            <PortalIcon name="refresh" />再来一次
          </RouterLink>
          <button type="button" class="iv-btn" :disabled="downloading" @click="handleDownloadPdf">
            <PortalIcon name="download" />{{ downloading ? '正在导出 PDF…' : '下载报告' }}
          </button>
        </div>
      </template>
    </div>
  </div>
</template>
