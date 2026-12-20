<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ApiError } from '@yunshu/shared/api'
import { useRoute, useRouter } from 'vue-router'
import { message, sessionEnded, useAccount } from '../account'
import { selectionId } from '../learning'
import {
  DIFFICULTY_LABELS, QUESTION_TYPE_LABELS, SESSION_STATUS_LABELS, SESSION_TYPE_LABELS,
  abandonPracticeSession, createPracticeSession, getPracticeSession, listPracticeSessions,
  optionLetter, presentPracticeQuestion, submitPracticeAnswer,
  type OrderMode, type PracticeItem, type PracticeSessionDetail, type PracticeSessionSummary,
  type PresentedQuestion, type QuestionType,
} from '../practice'
import PortalIcon from '../components/PortalIcon.vue'
import '../styles/practice.css'

const route = useRoute()
const router = useRouter()
const account = useAccount()

const initializing = ref(false)
const busy = ref(false)
const submitting = ref(false)
const error = ref('')
const notice = ref('')

const activeSession = ref<PracticeSessionSummary | null>(null)
const history = ref<PracticeSessionSummary[]>([])
const sessionDetail = ref<PracticeSessionDetail | null>(null)
const pendingStart = ref<{
  session_type: 'stage' | 'random' | 'mistake'
  stage_id?: number
  question_id?: number
  order_mode?: OrderMode
  question_type?: QuestionType
} | null>(null)

const currentIndex = ref(0)
const presented = ref<PresentedQuestion | null>(null)
const loadingItem = ref(false)
const selectedOrders = ref<number[]>([])
const shortAnswer = ref('')
const showSummary = ref(false)

const items = computed(() => sessionDetail.value?.items ?? [])
const currentItem = computed<PracticeItem | undefined>(() => items.value[currentIndex.value])
const currentSession = computed(() => sessionDetail.value?.session)
const progressPercent = computed(() => {
  const s = currentSession.value
  if (!s || !s.question_count) return 0
  return Math.min(100, Math.round((s.answered_count / s.question_count) * 100))
})
const accuracyText = computed(() => {
  const s = currentSession.value
  if (!s || !s.answered_count) return '—'
  return `${Math.round((s.correct_count / s.answered_count) * 100)}%`
})
const loginLink = computed(() => ({
  path: '/login',
  query: {
    redirect: '/practice',
    ...(route.query.stage_id ? { stage_id: String(route.query.stage_id) } : {}),
    ...(route.query.question_id ? { question_id: String(route.query.question_id) } : {}),
    ...(route.query.mode ? { mode: String(route.query.mode) } : {}),
    ...(route.query.continue ? { continue: String(route.query.continue) } : {}),
    ...(route.query.order ? { order: String(route.query.order) } : {}),
  },
}))
const isShortCurrent = computed(() =>
  (currentItem.value?.attempt?.question_type_snapshot ?? presented.value?.question.question_type) === 'short_answer',
)
const activeType = computed(() =>
  currentItem.value?.attempt?.question_type_snapshot ?? presented.value?.question.question_type,
)

function sessionTitle(s: PracticeSessionSummary) {
  if (s.session_type === 'stage' && s.stage_name) return s.stage_name
  return SESSION_TYPE_LABELS[s.session_type]
}

async function refreshLobby() {
  if (!account.student) return
  const [inProgress, recent] = await Promise.all([
    listPracticeSessions({ status: 'in_progress', page: 1, page_size: 1 }),
    listPracticeSessions({ page: 1, page_size: 8 }),
  ])
  activeSession.value = inProgress.items[0] ?? null
  history.value = recent.items
}

async function openSession(sessionId: number, focusFirstPending = true) {
  error.value = ''
  notice.value = ''
  showSummary.value = false
  pendingStart.value = null
  const detail = await getPracticeSession(sessionId)
  sessionDetail.value = detail
  activeSession.value = detail.session.status === 'in_progress' ? detail.session : null
  if (detail.session.status === 'completed') {
    showSummary.value = true
    currentIndex.value = 0
    presented.value = null
    return
  }
  if (focusFirstPending) {
    const firstPending = detail.items.findIndex(item => item.item_status === 'pending')
    currentIndex.value = firstPending >= 0 ? firstPending : 0
  }
  await loadCurrentItem()
}

async function loadCurrentItem() {
  const s = currentSession.value
  const item = currentItem.value
  presented.value = null
  selectedOrders.value = []
  shortAnswer.value = ''
  error.value = ''
  if (!s || !item || item.item_status !== 'pending' || s.status !== 'in_progress') return
  loadingItem.value = true
  try {
    presented.value = await presentPracticeQuestion(s.id, item.question_id)
  } catch (cause) {
    if (sessionEnded(cause)) {
      account.setStudent()
      return
    }
    if (cause instanceof ApiError && cause.code === 'QUESTION_UNAVAILABLE') {
      notice.value = '题目已下架或暂不可用，已自动从本轮移除。'
      await openSession(s.id, true)
      return
    }
    error.value = message(cause)
  } finally {
    loadingItem.value = false
  }
}

async function startSession(payload: {
  session_type: 'stage' | 'random' | 'mistake'
  stage_id?: number
  question_id?: number
  order_mode?: OrderMode
  question_type?: QuestionType
}) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    const created = await createPracticeSession({
      session_type: payload.session_type,
      stage_id: payload.stage_id,
      question_id: payload.question_id,
      order_mode: payload.order_mode ?? 'random',
      question_type: payload.question_type,
      question_limit: 10,
    })
    await openSession(created.id, true)
  } catch (cause) {
    if (sessionEnded(cause)) {
      account.setStudent()
      return
    }
    if (cause instanceof ApiError && cause.code === 'ACTIVE_PRACTICE_EXISTS') {
      pendingStart.value = payload
      await refreshLobby()
      return
    }
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}

async function abandonAndStart() {
  if (!activeSession.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await abandonPracticeSession(activeSession.value.id)
    activeSession.value = null
    const next = pendingStart.value
    pendingStart.value = null
    if (next) {
      const created = await createPracticeSession({
        session_type: next.session_type,
        stage_id: next.stage_id,
        question_id: next.question_id,
        order_mode: next.order_mode ?? 'random',
        question_type: next.question_type,
        question_limit: 10,
      })
      await openSession(created.id, true)
    } else {
      sessionDetail.value = null
      await refreshLobby()
    }
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}

async function abandonCurrent() {
  const s = currentSession.value
  if (!s || busy.value || s.status !== 'in_progress') return
  if (!window.confirm('确认放弃本轮练习？已判定作答和错题会保留，但本轮不计入完整练习。')) return
  busy.value = true
  error.value = ''
  try {
    await abandonPracticeSession(s.id)
    sessionDetail.value = null
    presented.value = null
    showSummary.value = false
    notice.value = '已放弃本轮练习，已判定记录已保留。'
    await refreshLobby()
    void router.replace('/practice')
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}

function toggleOption(order: number) {
  if (!presented.value || submitting.value || currentItem.value?.item_status === 'answered') return
  if (presented.value.question.question_type === 'multiple') {
    const idx = selectedOrders.value.indexOf(order)
    if (idx >= 0) selectedOrders.value.splice(idx, 1)
    else selectedOrders.value.push(order)
    selectedOrders.value.sort((a, b) => a - b)
  } else {
    selectedOrders.value = [order]
  }
}

async function submitAnswer() {
  const s = currentSession.value
  const item = currentItem.value
  const view = presented.value
  if (!s || !item || !view || submitting.value) return

  if (view.question.question_type === 'short_answer') {
    if (!shortAnswer.value.trim()) {
      error.value = '请先输入你的作答内容再提交批改。'
      return
    }
  } else if (!selectedOrders.value.length) {
    error.value = '请先选择答案选项。'
    return
  }

  submitting.value = true
  error.value = ''
  notice.value = ''
  try {
    const result = await submitPracticeAnswer(s.id, item.question_id, {
      presentation_token: view.presentation_token,
      ...(view.question.question_type === 'short_answer'
        ? { submitted_answer: shortAnswer.value.trim() }
        : { selected_orders: selectedOrders.value }),
    })
    if (sessionDetail.value) {
      sessionDetail.value.session = result.session
      const target = sessionDetail.value.items.find(row => row.question_id === item.question_id)
      if (target) {
        target.item_status = 'answered'
        target.attempt = result.attempt
      }
      if (result.session.status !== 'in_progress') activeSession.value = null
    }
  } catch (cause) {
    if (sessionEnded(cause)) {
      account.setStudent()
      return
    }
    if (cause instanceof ApiError && cause.code === 'QUESTION_CHANGED') {
      notice.value = '题目内容已更新，正在为你重新加载本题…'
      await loadCurrentItem()
      return
    }
    if (cause instanceof ApiError && cause.code === 'QUESTION_UNAVAILABLE') {
      notice.value = '本题已下架或暂不可用，已从本轮移除。'
      await openSession(s.id, true)
      return
    }
    // 简答 AI 判分失败（如 503）时保留已输入的作答，方便学员直接重试。
    error.value = message(cause)
  } finally {
    submitting.value = false
  }
}

async function selectQuestion(index: number) {
  if (submitting.value) return
  showSummary.value = false
  currentIndex.value = index
  await loadCurrentItem()
}

async function goNext() {
  if (!sessionDetail.value) return
  const nextPending = items.value.findIndex((item, idx) => idx > currentIndex.value && item.item_status === 'pending')
  if (nextPending >= 0) {
    await selectQuestion(nextPending)
    return
  }
  const anyPending = items.value.findIndex(item => item.item_status === 'pending')
  if (anyPending >= 0) {
    await selectQuestion(anyPending)
    return
  }
  if (currentIndex.value < items.value.length - 1) {
    await selectQuestion(currentIndex.value + 1)
  } else {
    showSummary.value = true
  }
}

function exitToLobby() {
  sessionDetail.value = null
  presented.value = null
  showSummary.value = false
  pendingStart.value = null
  void router.replace('/practice')
  void refreshLobby()
}

async function restartLikeCurrent() {
  const s = currentSession.value
  if (!s) return
  if (s.session_type === 'stage' && s.stage_id) {
    await startSession({ session_type: 'stage', stage_id: s.stage_id, order_mode: 'random' })
  } else if (s.session_type === 'mistake') {
    await startSession({ session_type: 'mistake' })
  } else {
    await startSession({ session_type: 'random' })
  }
}

async function init() {
  if (!account.student) return
  initializing.value = true
  error.value = ''
  notice.value = ''
  try {
    await refreshLobby()
    const stageId = selectionId(route.query.stage_id)
    const questionId = selectionId(route.query.question_id)
    const mode = route.query.mode
    const wantContinue = route.query.continue === 'true'
    const order: OrderMode = route.query.order === 'sequential' ? 'sequential' : 'random'

    if (wantContinue) {
      if (activeSession.value) await openSession(activeSession.value.id, true)
      else notice.value = '当前没有未完成的练习，可以选择下面的方式开始新一轮刷题。'
      return
    }
    if (mode === 'mistake') {
      const target = {
        session_type: 'mistake' as const,
        ...(questionId ? { question_id: questionId } : {}),
        order_mode: 'random' as const,
      }
      if (activeSession.value) pendingStart.value = target
      else await startSession(target)
      return
    }
    if (stageId) {
      const target = { session_type: 'stage' as const, stage_id: stageId, order_mode: order }
      if (activeSession.value) pendingStart.value = target
      else await startSession(target)
      return
    }
    if (mode === 'random') {
      const target = { session_type: 'random' as const, order_mode: 'random' as const }
      if (activeSession.value) pendingStart.value = target
      else await startSession(target)
    }
  } catch (cause) {
    if (sessionEnded(cause)) account.setStudent()
    else error.value = message(cause)
  } finally {
    initializing.value = false
  }
}

watch(() => [account.student?.id, route.fullPath], () => {
  if (!account.student) {
    sessionDetail.value = null
    activeSession.value = null
    return
  }
  if (!sessionDetail.value) void init()
})

onMounted(() => {
  if (account.student) void init()
})
</script>

<template>
  <div class="practice-page">
    <div class="pr-banner">
      <div class="wrap">
        <div>
          <nav aria-label="面包屑"><RouterLink to="/home">首页</RouterLink><PortalIcon name="next" />刷题练习</nav>
          <h1>刷题练习</h1>
          <p>客观题即时判分，简答题结合参考答案由 AI 大模型智能批改。</p>
        </div>
        <div class="pr-actions">
          <RouterLink v-if="account.student" class="pr-btn" to="/mistakes"><PortalIcon name="book" />我的错题</RouterLink>
          <RouterLink class="pr-btn" to="/questions"><PortalIcon name="book" />浏览题库</RouterLink>
        </div>
      </div>
    </div>

    <div class="wrap pr-body">
      <div v-if="!account.student" class="pr-card pr-center">
        <PortalIcon name="pen" />
        <h2>登录后开始刷题练习</h2>
        <p>刷题进度、客观题判分、简答题 AI 批改结果及错题记录都会自动保存到你的账号。</p>
        <div class="pr-actions">
          <RouterLink class="pr-btn primary" :to="loginLink">立即登录</RouterLink>
          <RouterLink class="pr-btn" to="/questions">先逛逛题库</RouterLink>
        </div>
      </div>

      <template v-else>
        <div v-if="notice" class="pr-notice" role="status">{{ notice }}</div>
        <div v-if="error && !currentSession" class="pr-error" role="alert">
          <span>{{ error }}</span>
          <button class="pr-btn" type="button" @click="init">重试</button>
        </div>

        <div v-if="initializing" class="pr-card pr-center" role="status">正在准备练习环境…</div>

        <!-- Lobby view -->
        <template v-else-if="!currentSession">
          <section v-if="activeSession" class="pr-card pr-resume">
            <div>
              <h3>{{ pendingStart ? '你有尚未完成的练习' : '继续上次练习' }}</h3>
              <p>
                {{ sessionTitle(activeSession) }} · 已答 {{ activeSession.answered_count }} / {{ activeSession.question_count }} 题
                <template v-if="pendingStart">。每名学员同时只能保留一轮进行中的练习。</template>
              </p>
            </div>
            <div class="pr-actions">
              <button class="pr-btn primary" type="button" :disabled="busy" @click="openSession(activeSession.id)">继续练习</button>
              <button v-if="pendingStart" class="pr-btn danger" type="button" :disabled="busy" @click="abandonAndStart">
                放弃旧练习并开始新练习
              </button>
              <button v-else class="pr-btn danger" type="button" :disabled="busy" @click="abandonAndStart">放弃旧练习</button>
            </div>
          </section>

          <section class="pr-modes" aria-label="练习模式">
            <button class="pr-mode" type="button" :disabled="busy" @click="startSession({ session_type: 'random' })">
              <span class="pr-mode-icon"><PortalIcon name="dice" /></span>
              <h3>全库随机 10 题</h3>
              <p>从已上架的单选题、多选题、判断题与简答题中随机抽取最多 10 题快速训练。</p>
            </button>
            <RouterLink class="pr-mode" to="/questions">
              <span class="pr-mode-icon"><PortalIcon name="layers" /></span>
              <h3>按阶段专项练习</h3>
              <p>前往题库中心选择学科与阶段，按顺序或随机方式完成针对性刷题。</p>
            </RouterLink>
            <div class="pr-mode">
              <span class="pr-mode-icon"><PortalIcon name="spark" /></span>
              <h3>按题型突破</h3>
              <p>直接抽取指定题型的最多 10 道题进行专项巩固。</p>
              <div class="pr-type-chips">
                <button v-for="(label, key) in QUESTION_TYPE_LABELS" :key="key" type="button" :disabled="busy"
                  @click="startSession({ session_type: 'random', question_type: key })">{{ label }}</button>
              </div>
            </div>
          </section>

          <section class="pr-card">
            <h2>最近练习记录</h2>
            <p v-if="!history.length" style="color:var(--muted);font-size:14px;margin-top:10px">暂无练习记录，现在开始你的第一轮训练吧。</p>
            <div v-else class="pr-history-list">
              <div v-for="item in history" :key="item.id" class="pr-history-row">
                <div>
                  <strong>{{ sessionTitle(item) }}</strong>
                  <small>
                    已答 {{ item.answered_count }} / {{ item.question_count }} 题 ·
                    答对 {{ item.correct_count }} 题 ·
                    {{ item.started_at.slice(0, 16).replace('T', ' ') }}
                  </small>
                </div>
                <div class="pr-actions">
                  <span class="pr-status-pill" :class="item.status">{{ SESSION_STATUS_LABELS[item.status] }}</span>
                  <button class="pr-btn" type="button" @click="openSession(item.id)">
                    {{ item.status === 'in_progress' ? '继续' : '查看' }}
                  </button>
                </div>
              </div>
            </div>
          </section>
        </template>

        <!-- Active or completed session -->
        <div v-else class="pr-workspace">
          <aside class="pr-sidebar" aria-label="答题卡">
            <div>
              <button class="pr-btn" type="button" style="width:100%;margin-bottom:14px" @click="exitToLobby">← 返回练习中心</button>
              <h2>{{ sessionTitle(currentSession) }}</h2>
              <p style="font-size:12px;color:var(--muted);margin-top:4px">{{ currentSession.subject_name || SESSION_TYPE_LABELS[currentSession.session_type] }}</p>
            </div>
            <div>
              <div class="pr-progress-text">
                <span>答题进度</span>
                <span>{{ currentSession.answered_count }} / {{ currentSession.question_count }}</span>
              </div>
              <div class="pr-progress-bar"><div :style="{ width: progressPercent + '%' }" /></div>
            </div>
            <div class="pr-sheet" role="group" aria-label="题号导航">
              <button v-for="(item, idx) in items" :key="item.question_id" type="button"
                :class="{
                  current: !showSummary && idx === currentIndex,
                  correct: item.item_status === 'answered' && item.attempt?.is_correct,
                  wrong: item.item_status === 'answered' && item.attempt && !item.attempt.is_correct,
                  removed: item.item_status === 'removed',
                }"
                :disabled="submitting"
                @click="selectQuestion(idx)">
                {{ item.question_order }}
              </button>
            </div>
            <div class="pr-legend">
              <span><i class="correct" />答对/通过</span>
              <span><i class="wrong" />答错/待加强</span>
              <span><i />待作答</span>
            </div>
            <button v-if="currentSession.status === 'completed'" class="pr-btn primary" type="button" @click="showSummary = true">
              查看本轮总结
            </button>
            <button v-else-if="currentSession.status === 'in_progress'" class="pr-btn danger" type="button"
              :disabled="busy || submitting" @click="abandonCurrent">
              放弃练习
            </button>
          </aside>

          <main class="pr-main">
            <!-- Summary view -->
            <section v-if="showSummary" class="pr-card">
              <div class="pr-qmeta">
                <span class="pr-badge">{{ SESSION_STATUS_LABELS[currentSession.status] }}</span>
                <span class="pr-meta-muted">{{ sessionTitle(currentSession) }}</span>
              </div>
              <h2>本轮练习完成</h2>
              <p style="color:var(--muted);margin-top:6px">答错或简答未达 6 分的题目已自动加入错题本，可点击左侧题号回顾逐题解析。</p>
              <dl class="pr-summary-stats">
                <div><dt>已作答题数</dt><dd>{{ currentSession.answered_count }} / {{ currentSession.question_count }}</dd></div>
                <div><dt>答对 / 通过</dt><dd>{{ currentSession.correct_count }}</dd></div>
                <div><dt>正确率</dt><dd>{{ accuracyText }}</dd></div>
              </dl>
              <div class="pr-actions">
                <button class="pr-btn primary" type="button" :disabled="busy" @click="restartLikeCurrent">再来一轮</button>
                <button class="pr-btn" type="button" @click="showSummary = false; currentIndex = 0">回顾答题详情</button>
                <RouterLink v-if="currentSession.session_type === 'mistake'" class="pr-btn" to="/mistakes">返回我的错题</RouterLink>
                <RouterLink class="pr-btn" to="/questions">返回题库</RouterLink>
              </div>
            </section>

            <!-- Question card -->
            <section v-else-if="currentItem" class="pr-card">
              <div v-if="error" class="pr-error" role="alert" style="margin-bottom:16px">
                <span>{{ error }}</span>
                <button v-if="currentItem.item_status === 'pending' && !presented" class="pr-btn" type="button" @click="loadCurrentItem">重新加载</button>
              </div>

              <div v-if="currentItem.item_status === 'removed'" class="pr-center">
                <p>本题已下架或暂不可用，已从本轮练习中移除。</p>
                <button class="pr-btn primary" type="button" @click="goNext">继续下一题</button>
              </div>

              <div v-else-if="loadingItem" class="pr-center" role="status">正在加载题目…</div>

              <template v-else-if="currentItem.attempt || presented">
                <div class="pr-qmeta">
                  <span class="pr-badge">第 {{ currentItem.question_order }} 题</span>
                  <span v-if="activeType" class="pr-badge">{{ QUESTION_TYPE_LABELS[activeType] }}</span>
                  <span v-if="presented?.question.difficulty || currentItem.difficulty" class="pr-badge"
                    :class="presented?.question.difficulty ?? currentItem.difficulty ?? ''">
                    {{ DIFFICULTY_LABELS[(presented?.question.difficulty ?? currentItem.difficulty)!] }}
                  </span>
                  <span v-if="presented?.question.stage_name" class="pr-meta-muted">{{ presented.question.stage_name }}</span>
                </div>

                <p class="pr-prompt">{{ currentItem.attempt?.prompt_snapshot ?? presented?.question.prompt }}</p>

                <!-- Objective options -->
                <div v-if="!isShortCurrent" class="pr-options">
                  <template v-if="currentItem.attempt">
                    <div v-for="opt in currentItem.attempt.options" :key="opt.option_order" class="pr-option"
                      :class="{
                        correct: opt.is_correct_snapshot,
                        wrong: opt.is_selected && !opt.is_correct_snapshot,
                      }">
                      <span class="opt-key">{{ optionLetter(opt.option_order) }}</span>
                      <span>
                        {{ opt.content_snapshot }}
                        <strong v-if="opt.is_correct_snapshot">（正确答案）</strong>
                        <strong v-else-if="opt.is_selected">（你的选择）</strong>
                      </span>
                    </div>
                  </template>
                  <template v-else-if="presented">
                    <button v-for="opt in presented.options" :key="opt.option_order" type="button" class="pr-option"
                      :class="{ selected: selectedOrders.includes(opt.option_order) }"
                      :disabled="submitting" @click="toggleOption(opt.option_order)">
                      <span class="opt-key">{{ optionLetter(opt.option_order) }}</span>
                      <span>{{ opt.content }}</span>
                    </button>
                  </template>
                </div>

                <!-- Short answer area -->
                <div v-else class="pr-short-box">
                  <template v-if="currentItem.attempt">
                    <div class="pr-result-section" style="background:#f6f7fd;padding:14px 16px;border-radius:12px">
                      <h4>你的作答</h4>
                      <div>{{ currentItem.attempt.submitted_answer }}</div>
                    </div>
                  </template>
                  <template v-else>
                    <label for="short-answer-input" style="font-size:14px;color:var(--muted)">
                      请输入你的回答（提交后将结合参考答案交由 AI 大模型评分，6 分及以上为通过）
                    </label>
                    <textarea id="short-answer-input" v-model="shortAnswer" maxlength="4000" :disabled="submitting"
                      placeholder="尽量覆盖核心概念、原理与关键步骤…" />
                    <div class="pr-short-meta">
                      <span>{{ shortAnswer.length }} / 4000 字</span>
                      <button class="pr-btn primary" type="button" :disabled="submitting" @click="submitAnswer">
                        {{ submitting ? 'AI 批改中…' : '提交并 AI 批改' }}
                      </button>
                    </div>
                    <div v-if="submitting" class="pr-grading-loading" role="status">
                      <span class="pr-spinner" aria-hidden="true" />
                      <span>AI 阅卷助手正在对照参考答案进行评分与点评，请稍候…</span>
                    </div>
                  </template>
                </div>

                <!-- Result & analysis -->
                <div v-if="currentItem.attempt" class="pr-result-card" style="margin-top:20px"
                  :class="currentItem.attempt.is_correct ? 'correct' : 'wrong'">
                  <div class="pr-result-head">
                    <strong>
                      <template v-if="isShortCurrent">
                        {{ currentItem.attempt.is_correct ? 'AI 批改通过' : 'AI 批改待加强（已记入错题）' }}
                      </template>
                      <template v-else>
                        {{ currentItem.attempt.is_correct ? '回答正确' : '回答错误（已记入错题）' }}
                      </template>
                    </strong>
                    <span v-if="currentItem.attempt.ai_score !== null" class="pr-score-badge">
                      {{ currentItem.attempt.ai_score }} / 10 分
                    </span>
                  </div>
                  <div v-if="currentItem.attempt.ai_feedback" class="pr-result-section">
                    <h4>AI 评语</h4>
                    <div>{{ currentItem.attempt.ai_feedback }}</div>
                  </div>
                  <div v-if="currentItem.attempt.ai_key_points?.length" class="pr-result-section">
                    <h4>核心要点</h4>
                    <div class="pr-points">
                      <span v-for="pt in currentItem.attempt.ai_key_points" :key="pt">{{ pt }}</span>
                    </div>
                  </div>
                  <div v-if="currentItem.attempt.reference_answer_snapshot" class="pr-result-section">
                    <h4>参考答案</h4>
                    <div>{{ currentItem.attempt.reference_answer_snapshot }}</div>
                  </div>
                  <div v-if="currentItem.attempt.explanation_snapshot" class="pr-result-section">
                    <h4>答案解析</h4>
                    <div>{{ currentItem.attempt.explanation_snapshot }}</div>
                  </div>
                </div>

                <footer class="pr-foot">
                  <button class="pr-btn" type="button" :disabled="currentIndex <= 0 || submitting"
                    @click="selectQuestion(currentIndex - 1)">上一题</button>
                  <div class="pr-actions">
                    <button v-if="!currentItem.attempt && !isShortCurrent && presented" class="pr-btn primary" type="button"
                      :disabled="submitting || !selectedOrders.length" @click="submitAnswer">
                      {{ submitting ? '判分中…' : '确认提交' }}
                    </button>
                    <button v-else-if="currentItem.attempt" class="pr-btn primary" type="button" @click="goNext">
                      {{ currentSession.status === 'completed' && currentIndex === items.length - 1 ? '查看本轮总结' : '下一题' }}
                    </button>
                  </div>
                </footer>
              </template>
            </section>
          </main>
        </div>
      </template>
    </div>
  </div>
</template>
