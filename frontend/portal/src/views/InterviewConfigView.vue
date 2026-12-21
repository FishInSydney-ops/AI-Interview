<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message, useAccount } from '../account'
import PortalIcon from '../components/PortalIcon.vue'
import {
  INTERVIEW_DIFFICULTY_DESCS,
  INTERVIEW_DIFFICULTY_LABELS,
  abandonInterviewSession,
  createInterviewSession,
  formatDurationText,
  getInterviewConfig,
  type InterviewConfig,
  type InterviewDifficulty,
  type InterviewDirection,
} from '../interview'
import '../styles/interview.css'

const account = useAccount()
const route = useRoute()
const router = useRouter()

const config = ref<InterviewConfig | null>(null)
const loading = ref(true)
const error = ref('')
const submitError = ref('')
const busy = ref(false)
const abandoning = ref(false)

const selectedSubjectId = ref<number | null>(null)
const selectedDifficulty = ref<InterviewDifficulty>('medium')
const selectedCount = ref<number>(10)

let controller: AbortController | undefined

const selectedDirection = computed<InterviewDirection | null>(() =>
  config.value?.directions.find(item => item.id === selectedSubjectId.value) ?? null,
)

const hasAnyAvailableDirection = computed(() =>
  Boolean(config.value?.directions.some(item => item.question_count > 0)),
)

const matchingDifficultyCount = computed(() => {
  const dir = selectedDirection.value
  if (!dir) return 0
  if (selectedDifficulty.value === 'easy') return dir.easy_count
  if (selectedDifficulty.value === 'medium') return dir.medium_count
  return dir.hard_count
})

const shortfallNotice = computed(() => {
  const dir = selectedDirection.value
  if (!dir || dir.question_count === 0) return ''
  if (dir.question_count < selectedCount.value) {
    return `当前方向共有 ${dir.question_count} 道已上架面试题，少于所选 ${selectedCount.value} 题，将按实际可用 ${dir.question_count} 题进行面试。`
  }
  if (matchingDifficultyCount.value < selectedCount.value) {
    return `当前「${INTERVIEW_DIFFICULTY_LABELS[selectedDifficulty.value]}」难度有 ${matchingDifficultyCount.value} 题，不足部分将从同方向其他难度的已上架题目中随机补足。`
  }
  return ''
})

const quotaExhausted = computed(() =>
  account.student !== null && config.value !== null && (config.value.today_remaining_count ?? 0) <= 0,
)

const canStart = computed(() => {
  if (!account.student || !config.value || busy.value) return false
  if (config.value.active_session) return false
  if (!selectedDirection.value || selectedDirection.value.question_count <= 0) return false
  if (quotaExhausted.value) return false
  return true
})

function applyInitialSelection(data: InterviewConfig) {
  const querySubject = Number(route.query.subject_id)
  const queryDiff = String(route.query.difficulty ?? '')
  const queryCount = Number(route.query.question_count)

  if (['easy', 'medium', 'hard'].includes(queryDiff)) {
    selectedDifficulty.value = queryDiff as InterviewDifficulty
  }
  if (data.question_count_options.includes(queryCount)) {
    selectedCount.value = queryCount
  } else if (data.question_count_options.includes(10)) {
    selectedCount.value = 10
  } else if (data.question_count_options.length) {
    selectedCount.value = data.question_count_options[0]
  }

  const matchedQuery = data.directions.find(item => item.id === querySubject && item.question_count > 0)
  if (matchedQuery) {
    selectedSubjectId.value = matchedQuery.id
    return
  }
  const current = data.directions.find(item => item.id === selectedSubjectId.value && item.question_count > 0)
  if (current) {
    selectedSubjectId.value = current.id
    return
  }
  const firstAvailable = data.directions.find(item => item.question_count > 0)
  selectedSubjectId.value = firstAvailable ? firstAvailable.id : null
}

async function loadConfig() {
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  error.value = ''
  try {
    const data = await getInterviewConfig(current.signal)
    config.value = data
    applyInitialSelection(data)
  } catch (cause) {
    if (!current.signal.aborted) error.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}

watch(() => account.student?.id, () => {
  void loadConfig()
}, { immediate: true })

onUnmounted(() => controller?.abort())

function directionBadgeText(name: string, icon: string | null) {
  if (icon && icon.trim().length <= 4 && !icon.startsWith('http') && !icon.startsWith('/')) {
    return icon.trim()
  }
  return name.slice(0, 1).toUpperCase()
}

function difficultyCount(dir: InterviewDirection | null, diff: InterviewDifficulty) {
  if (!dir) return 0
  if (diff === 'easy') return dir.easy_count
  if (diff === 'medium') return dir.medium_count
  return dir.hard_count
}

async function startInterview() {
  if (!account.student) {
    await router.push({ path: '/login', query: { redirect: route.fullPath } })
    return
  }
  if (!canStart.value || !selectedDirection.value) return
  busy.value = true
  submitError.value = ''
  try {
    const detail = await createInterviewSession({
      subject_id: selectedDirection.value.id,
      difficulty: selectedDifficulty.value,
      question_count: selectedCount.value,
    })
    await router.push(`/interview/session/${detail.session.id}?fresh=1`)
  } catch (cause) {
    submitError.value = message(cause)
    await loadConfig()
  } finally {
    busy.value = false
  }
}

async function abandonActive() {
  const active = config.value?.active_session
  if (!active || abandoning.value) return
  abandoning.value = true
  submitError.value = ''
  try {
    await abandonInterviewSession(active.id)
    await loadConfig()
  } catch (cause) {
    submitError.value = message(cause)
  } finally {
    abandoning.value = false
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
            <span>AI 面试</span>
          </nav>
          <h1>AI 模拟面试</h1>
          <p>基于真实面试题库，支持动态追问、实时评分与 PDF 评估报告导出</p>
        </div>
        <RouterLink v-if="account.student" to="/interview/history" class="iv-banner-action">
          <PortalIcon name="history" />面试记录
        </RouterLink>
      </div>
    </section>

    <div class="iv-config-wrap">
      <div v-if="error" class="iv-alert error" role="alert">
        <span>{{ error }}</span>
        <button type="button" class="iv-btn sm" @click="loadConfig">重新加载</button>
      </div>

      <div v-if="config?.active_session" class="iv-resume-card" role="region" aria-label="未完成面试">
        <div>
          <h3>你有一场未完成的 AI 面试</h3>
          <p>
            {{ config.active_session.subject_name_snapshot }} ·
            {{ INTERVIEW_DIFFICULTY_LABELS[config.active_session.difficulty] }}难度 ·
            已答 {{ config.active_session.answered_count }}/{{ config.active_session.question_count }} 题 ·
            用时 {{ formatDurationText(config.active_session.elapsed_seconds) }}
          </p>
        </div>
        <div class="iv-actions">
          <RouterLink :to="`/interview/session/${config.active_session.id}`" class="iv-btn primary">
            继续面试
          </RouterLink>
          <button type="button" class="iv-btn danger" :disabled="abandoning" @click="abandonActive">
            {{ abandoning ? '处理中…' : '放弃并重选' }}
          </button>
        </div>
      </div>

      <div v-if="!account.student" class="iv-alert info">
        <span>登录后即可开始 AI 模拟面试、保存历史记录并下载 PDF 评估报告。</span>
        <RouterLink :to="{ path: '/login', query: { redirect: route.fullPath } }" class="iv-btn primary sm">
          立即登录
        </RouterLink>
      </div>

      <div v-if="config && !config.ai_configured" class="iv-alert warn" role="status">
        <span>AI 大模型服务尚未配置，开始后暂无法执行智能追问与评分，请先在服务端配置 LLM 参数。</span>
      </div>

      <div class="iv-card">
        <div class="iv-config-head">
          <h2>面试配置</h2>
          <p>选择技术方向与难度，题目严格抽取自已上架面试题库</p>
        </div>

        <div v-if="loading" class="iv-alert info" role="status">正在加载面试配置…</div>

        <template v-else-if="config">
          <div class="iv-sec-title">
            <span>选择技术方向</span>
            <small>暂无题目的方向暂不可选，待题库补充后自动开放</small>
          </div>
          <div class="iv-dir-grid" role="radiogroup" aria-label="技术方向">
            <button
              v-for="dir in config.directions"
              :key="dir.id"
              type="button"
              role="radio"
              class="iv-dir-item"
              :class="{
                selected: selectedSubjectId === dir.id && dir.question_count > 0,
                empty: dir.question_count === 0,
              }"
              :aria-checked="selectedSubjectId === dir.id && dir.question_count > 0"
              :disabled="dir.question_count === 0"
              @click="selectedSubjectId = dir.id"
            >
              <span class="iv-dir-icon" :style="{ background: dir.theme_color || '#6252d9' }">
                {{ directionBadgeText(dir.name, dir.icon) }}
              </span>
              <span class="iv-dir-name">{{ dir.name }}</span>
              <span class="iv-dir-count">
                {{ dir.question_count > 0 ? `${dir.question_count} 道题` : '暂无题目' }}
              </span>
            </button>
          </div>

          <div v-if="!hasAnyAvailableDirection" class="iv-alert warn" style="margin-bottom: 24px;">
            <span>当前各方向均暂无已上架面试题，请待题库填充上架后再来体验 AI 面试。</span>
          </div>

          <div class="iv-sec-title">
            <span>选择面试难度</span>
            <small v-if="selectedDirection">当前方向共 {{ selectedDirection.question_count }} 题可用</small>
          </div>
          <div class="iv-diff-grid" role="radiogroup" aria-label="面试难度">
            <button
              v-for="diff in (['easy', 'medium', 'hard'] as InterviewDifficulty[])"
              :key="diff"
              type="button"
              role="radio"
              class="iv-diff-item"
              :class="[diff, { selected: selectedDifficulty === diff }]"
              :aria-checked="selectedDifficulty === diff"
              @click="selectedDifficulty = diff"
            >
              <div class="iv-diff-head">
                <span class="iv-diff-badge" :class="diff">{{ INTERVIEW_DIFFICULTY_LABELS[diff] }}</span>
                <span v-if="selectedDirection" class="iv-diff-meta">
                  {{ difficultyCount(selectedDirection, diff) }} 题
                </span>
              </div>
              <strong>{{ INTERVIEW_DIFFICULTY_DESCS[diff].title }}</strong>
              <p>{{ INTERVIEW_DIFFICULTY_DESCS[diff].desc }}</p>
            </button>
          </div>

          <div class="iv-sec-title">
            <span>面试设置</span>
          </div>
          <div class="iv-settings-grid">
            <label class="iv-setting-item" for="iv-question-count">
              <span>面试题目数量</span>
              <select id="iv-question-count" v-model.number="selectedCount">
                <option v-for="cnt in config.question_count_options" :key="cnt" :value="cnt">
                  {{ cnt }} 题
                </option>
              </select>
            </label>
            <div class="iv-setting-item">
              <span>回答超时时间</span>
              <span class="iv-setting-fixed">{{ Math.round(config.answer_timeout_seconds / 60) }} 分钟 / 题</span>
            </div>
          </div>

          <p v-if="shortfallNotice" class="iv-config-tip" role="status">{{ shortfallNotice }}</p>

          <div class="iv-quota-box">
            <p v-if="account.student">
              今日剩余 AI 面试次数：<strong>{{ config.today_remaining_count }}</strong> / {{ config.daily_quota }} 次
            </p>
            <p v-else>
              每日 AI 面试限额：<strong>{{ config.daily_quota }}</strong> 次（按北京时间 0 点重置）
            </p>
            <p class="iv-quota-note">
              每次面试均以固定自我介绍开场（不计入题数），正式题目根据你的介绍与作答从题库动态抽取；每题支持 1–2 轮追问（不计入题数），所有题目将在面试结束后统一由 AI 评分。
            </p>
          </div>

          <div v-if="submitError" class="iv-alert error" role="alert" style="margin-bottom: 16px;">
            <span>{{ submitError }}</span>
          </div>

          <button
            v-if="account.student"
            type="button"
            class="iv-btn primary iv-start-btn"
            :disabled="!canStart"
            @click="startInterview"
          >
            <template v-if="busy">正在初始化 AI 面试官…</template>
            <template v-else-if="config.active_session">请先完成或放弃当前未完成面试</template>
            <template v-else-if="quotaExhausted">今日面试次数已用完（明日 0 点重置）</template>
            <template v-else-if="!hasAnyAvailableDirection">暂无已上架面试题</template>
            <template v-else>开始 AI 面试</template>
          </button>
          <RouterLink
            v-else
            :to="{ path: '/login', query: { redirect: route.fullPath } }"
            class="iv-btn primary iv-start-btn"
          >
            登录后开始 AI 面试
          </RouterLink>
        </template>
      </div>
    </div>
  </div>
</template>
