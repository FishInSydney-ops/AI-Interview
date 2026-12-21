<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message, sessionEnded, useAccount } from '../account'
import PortalIcon from '../components/PortalIcon.vue'
import {
  INTERVIEW_DIFFICULTY_LABELS,
  abandonInterviewSession,
  finishInterviewSession,
  formatDuration,
  getInterviewSession,
  sendInterviewMessage,
  syncInterviewProgress,
  type InterviewItem,
  type InterviewMessage,
  type InterviewSessionSummary,
} from '../interview'
import '../styles/interview.css'

interface SpeechRecognitionEventLike {
  resultIndex: number
  results: {
    length: number
    [index: number]: { isFinal: boolean; 0: { transcript: string } }
  }
}

interface SpeechRecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: SpeechRecognitionEventLike) => void) | null
  onend: (() => void) | null
  onerror: ((event: { error: string }) => void) | null
  start: () => void
  stop: () => void
}

const route = useRoute()
const router = useRouter()
const account = useAccount()

const sessionId = computed(() => Number(route.params.sessionId))
const loading = ref(true)
const loadError = ref('')
const actionError = ref('')
const draft = ref('')
const sending = ref(false)
const finishing = ref(false)
const online = ref(typeof navigator !== 'undefined' ? navigator.onLine : true)
const sidebarOpen = ref(true)

const session = ref<InterviewSessionSummary | null>(null)
const items = ref<InterviewItem[]>([])
const messages = ref<InterviewMessage[]>([])
const averageScore = ref<number | null>(null)
void averageScore

const elapsedSeconds = ref(0)
const questionSeconds = ref(0)

const showResumeModal = ref(false)
const showEndModal = ref(false)
const showCompleteModal = ref(false)

const ttsEnabled = ref(true)
const speakingMsgId = ref<number | null>(null)
const isRecording = ref(false)
const voiceHint = ref('')

const messagesEl = ref<HTMLDivElement | null>(null)
const textareaEl = ref<HTMLTextAreaElement | null>(null)

let timerHandle: ReturnType<typeof setInterval> | undefined
let lastSyncAt = 0
let recognition: SpeechRecognitionLike | null = null
let controller: AbortController | undefined

const progressPercent = computed(() => {
  if (!session.value || session.value.question_count === 0) return 0
  return Math.min(100, Math.round((session.value.answered_count / session.value.question_count) * 100))
})

const currentItem = computed<InterviewItem | null>(() => {
  if (!session.value || session.value.phase === 'intro') return null
  return items.value.find(item => item.question_order === session.value?.current_order) ?? null
})

const isAllAnsweredWaitingScore = computed(() =>
  Boolean(
    session.value
    && session.value.status === 'in_progress'
    && session.value.answered_count >= session.value.question_count
    && session.value.question_count > 0,
  ),
)

const sidebarSlots = computed(() => {
  const total = session.value?.question_count ?? 0
  const byOrder = new Map(items.value.map(item => [item.question_order, item]))
  return Array.from({ length: total }, (_, idx) => {
    const order = idx + 1
    return { order, item: byOrder.get(order) ?? null }
  })
})

const currentDisplayOrder = computed(() => {
  if (!session.value) return 0
  if (session.value.phase === 'intro') return 0
  return session.value.current_order
})

const questionTimeoutSeconds = computed(() => session.value?.answer_timeout_seconds ?? 300)
const remainingQuestionSeconds = computed(() => questionTimeoutSeconds.value - questionSeconds.value)
const inputDisabled = computed(() =>
  sending.value
  || finishing.value
  || !session.value
  || session.value.status !== 'in_progress'
  || isAllAnsweredWaitingScore.value,
)

const sendingStatusText = computed(() => {
  if (!session.value) return 'AI 面试官处理中…'
  if (session.value.phase === 'intro') {
    return 'AI 面试官正在阅读你的自我介绍，并为你从题库动态匹配第 1 道面试题…'
  }
  if (
    session.value.current_order >= session.value.question_count
    && session.value.phase === 'followup'
    && (currentItem.value?.followup_count ?? 0) >= 2
  ) {
    return 'AI 正在对全部题目进行统一评分并生成评估报告，请稍候…'
  }
  return 'AI 面试官正在分析你的回答，准备追问或动态抽取下一题…'
})

const phasePlaceholder = computed(() => {
  if (!session.value) return '输入你的回答…'
  if (isAllAnsweredWaitingScore.value) return '全部题目已作答完毕，请点击右上角「结束面试」完成统一评分'
  if (session.value.phase === 'intro') return '请先介绍你自己、熟悉的技术栈和最近做的项目（Enter 发送，Shift+Enter 换行）…'
  if (session.value.phase === 'followup') return '请补充回答面试官的追问（Enter 发送，Shift+Enter 换行）…'
  return '输入你的回答，或点击麦克风语音输入（Enter 发送，Shift+Enter 换行）…'
})

function messageTag(msg: InterviewMessage) {
  if (msg.message_type === 'intro_prompt') return '固定开场 · 自我介绍'
  if (msg.message_type === 'question') return msg.item_order ? `第 ${msg.item_order} 题` : '正式提问'
  if (msg.message_type === 'followup_question') return '追问（不计题数）'
  if (msg.message_type === 'evaluation') return '点评'
  if (msg.message_type === 'closing') return '面试结语'
  return ''
}

function itemStatusText(item: InterviewItem | null) {
  if (!item) return '待抽取'
  if (item.status === 'answered') return '已作答'
  if (item.status === 'followup') return `追问 ${item.followup_count}/2`
  if (item.status === 'asking') return '作答中'
  if (item.status === 'skipped') return '已跳过'
  return '--'
}

function formatClock(iso: string) {
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(iso))
}

function stopSpeaking() {
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    window.speechSynthesis.cancel()
  }
  speakingMsgId.value = null
}

function speakMessage(msg: InterviewMessage, force = false) {
  if (!force && !ttsEnabled.value) return
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
    if (force) voiceHint.value = '当前浏览器不支持语音播报'
    return
  }
  if (speakingMsgId.value === msg.id && force) {
    stopSpeaking()
    return
  }
  stopSpeaking()
  const utterance = new SpeechSynthesisUtterance(msg.content)
  utterance.lang = 'zh-CN'
  utterance.rate = 1
  utterance.onend = () => {
    if (speakingMsgId.value === msg.id) speakingMsgId.value = null
  }
  utterance.onerror = () => {
    if (speakingMsgId.value === msg.id) speakingMsgId.value = null
  }
  speakingMsgId.value = msg.id
  window.speechSynthesis.speak(utterance)
}

function toggleTts() {
  ttsEnabled.value = !ttsEnabled.value
  if (!ttsEnabled.value) stopSpeaking()
}

function stopRecording() {
  isRecording.value = false
  if (recognition) {
    try { recognition.stop() } catch { /* ignore */ }
  }
}

function toggleVoice() {
  voiceHint.value = ''
  if (isRecording.value) {
    stopRecording()
    return
  }
  const win = window as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionLike
    webkitSpeechRecognition?: new () => SpeechRecognitionLike
  }
  const Ctor = win.SpeechRecognition || win.webkitSpeechRecognition
  if (!Ctor) {
    voiceHint.value = '当前浏览器不支持语音识别，请直接使用文字作答（建议使用 Chrome / Edge）。'
    return
  }
  if (!recognition) {
    const rec = new Ctor()
    rec.lang = 'zh-CN'
    rec.continuous = true
    rec.interimResults = true
    rec.onresult = event => {
      let chunk = ''
      for (let i = event.resultIndex; i < event.results.length; i++) {
        if (event.results[i].isFinal) chunk += event.results[i][0].transcript
      }
      if (chunk) {
        draft.value += chunk
        void nextTick(autoResize)
      }
    }
    rec.onend = () => { isRecording.value = false }
    rec.onerror = event => {
      isRecording.value = false
      if (event.error === 'not-allowed') voiceHint.value = '请先允许浏览器访问麦克风权限。'
      else if (event.error !== 'aborted') voiceHint.value = '语音识别中断，请重试或改用文字输入。'
    }
    recognition = rec
  }
  try {
    isRecording.value = true
    recognition.start()
  } catch {
    isRecording.value = false
    voiceHint.value = '无法启动语音识别，请检查麦克风设备。'
  }
}

function autoResize() {
  const el = textareaEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 150)}px`
}

async function scrollToBottom() {
  await nextTick()
  if (messagesEl.value) {
    messagesEl.value.scrollTop = messagesEl.value.scrollHeight
  }
}

function scrollToQuestion(order: number) {
  const container = messagesEl.value
  if (!container) return
  const target = container.querySelector(`[data-item-order="${order}"]`)
  if (target instanceof HTMLElement) {
    target.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
}

function startTimer() {
  stopTimer()
  timerHandle = setInterval(() => {
    if (!session.value || session.value.status !== 'in_progress') return
    elapsedSeconds.value += 1
    if (session.value.phase !== 'intro') {
      questionSeconds.value += 1
    }
    const now = Date.now()
    if (now - lastSyncAt >= 15000) {
      lastSyncAt = now
      void syncInterviewProgress(session.value.id, elapsedSeconds.value).catch(() => undefined)
    }
  }, 1000)
}

function stopTimer() {
  if (timerHandle) {
    clearInterval(timerHandle)
    timerHandle = undefined
  }
}

async function loadSession() {
  if (!Number.isInteger(sessionId.value) || sessionId.value <= 0) {
    loadError.value = '无效的面试会话编号'
    loading.value = false
    return
  }
  controller?.abort()
  const current = new AbortController()
  controller = current
  loading.value = true
  loadError.value = ''
  try {
    const data = await getInterviewSession(sessionId.value, current.signal)
    session.value = data.session
    items.value = data.items
    messages.value = data.messages
    averageScore.value = data.average_score
    elapsedSeconds.value = data.session.elapsed_seconds
    questionSeconds.value = 0

    if (data.session.status === 'completed') {
      await router.replace(`/interview/report/${data.session.id}`)
      return
    }
    if (data.session.status === 'abandoned') {
      loadError.value = '该场面试已放弃，请返回面试配置页重新发起。'
      return
    }

    const isFresh = route.query.fresh === '1'
    if (!isFresh && (data.messages.length > 1 || data.session.elapsed_seconds > 5)) {
      showResumeModal.value = true
    } else {
      startTimer()
      const lastAi = [...data.messages].reverse().find(m => m.role === 'ai')
      if (lastAi && isFresh) speakMessage(lastAi)
    }
    await scrollToBottom()
  } catch (cause) {
    if (sessionEnded(cause)) {
      await router.replace({ path: '/login', query: { redirect: route.fullPath } })
      return
    }
    if (!current.signal.aborted) loadError.value = message(cause)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}

function confirmResume() {
  showResumeModal.value = false
  startTimer()
}

async function restartFromResume() {
  if (!session.value) return
  showResumeModal.value = false
  try {
    await abandonInterviewSession(session.value.id)
  } catch {
    // Redirect to config where user can inspect status.
  }
  await router.replace({
    path: '/interview/config',
    query: {
      subject_id: String(session.value.subject_id),
      difficulty: session.value.difficulty,
      question_count: String(session.value.requested_count),
    },
  })
}

async function submitAnswer() {
  const content = draft.value.trim()
  if (!content || inputDisabled.value || !session.value) return
  stopRecording()
  stopSpeaking()
  sending.value = true
  actionError.value = ''
  const prevPhase = session.value.phase
  const prevOrder = session.value.current_order
  const sentContent = content
  draft.value = ''
  void nextTick(autoResize)
  try {
    const result = await sendInterviewMessage(session.value.id, {
      content: sentContent,
      elapsed_seconds: elapsedSeconds.value,
    })
    session.value = result.session
    items.value = result.items
    messages.value = result.messages
    averageScore.value = result.average_score
    elapsedSeconds.value = Math.max(elapsedSeconds.value, result.session.elapsed_seconds)
    if (result.session.phase !== prevPhase || result.session.current_order !== prevOrder) {
      questionSeconds.value = 0
    }
    await scrollToBottom()
    const latestAi = [...result.new_messages].reverse().find(m => m.role === 'ai')
    if (latestAi) speakMessage(latestAi)
    if (result.completed) {
      stopTimer()
      showCompleteModal.value = true
    }
  } catch (cause) {
    // Preserve draft so the learner never loses their typed answer on failure.
    draft.value = sentContent
    void nextTick(autoResize)
    if (sessionEnded(cause)) {
      await router.replace({ path: '/login', query: { redirect: route.fullPath } })
      return
    }
    actionError.value = message(cause)
    // Refresh in case the final answer was persisted before unified post-scoring returned 503.
    try {
      const latest = await getInterviewSession(session.value.id)
      session.value = latest.session
      items.value = latest.items
      messages.value = latest.messages
      if (latest.session.status === 'in_progress' && latest.session.answered_count >= latest.session.question_count) {
        draft.value = ''
        actionError.value = `${message(cause)}（本题作答已保存，可直接点击右上角「结束面试」重试统一评分）`
      }
    } catch {
      // Keep original draft and error message.
    }
  } finally {
    sending.value = false
  }
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    void submitAnswer()
  }
}

async function confirmFinish() {
  if (!session.value || finishing.value) return
  showEndModal.value = false
  stopSpeaking()
  stopRecording()
  finishing.value = true
  actionError.value = ''
  try {
    const result = await finishInterviewSession(session.value.id, elapsedSeconds.value)
    stopTimer()
    if (result.report_ready) {
      await router.replace(`/interview/report/${session.value.id}`)
    } else {
      await router.replace('/interview/config')
    }
  } catch (cause) {
    actionError.value = message(cause)
  } finally {
    finishing.value = false
  }
}

function handleNetwork() {
  online.value = navigator.onLine
}

onMounted(() => {
  window.addEventListener('online', handleNetwork)
  window.addEventListener('offline', handleNetwork)
  void loadSession()
})

onUnmounted(() => {
  controller?.abort()
  stopTimer()
  stopSpeaking()
  stopRecording()
  window.removeEventListener('online', handleNetwork)
  window.removeEventListener('offline', handleNetwork)
})
</script>

<template>
  <div class="ir-shell">
    <div v-if="loading" class="ir-layout" style="place-items: center; justify-content: center;">
      <div class="ir-loading"><span class="ir-spinner" />正在进入 AI 模拟面试间…</div>
    </div>

    <div v-else-if="loadError" class="ir-layout" style="place-items: center; justify-content: center;">
      <div class="ir-dialog">
        <h2>无法进入面试</h2>
        <p>{{ loadError }}</p>
        <div class="ir-dialog-actions">
          <RouterLink to="/interview/config" class="confirm" style="padding:10px 24px;border-radius:999px;">
            返回面试配置
          </RouterLink>
        </div>
      </div>
    </div>

    <div v-else-if="session" class="ir-layout">
      <div class="ir-main">
        <header class="ir-header">
          <div class="ir-header-top">
            <div class="ir-header-left">
              <RouterLink to="/interview/config" class="ir-back">← 退出面试</RouterLink>
              <div class="ir-title">
                <h1>AI 模拟面试</h1>
                <p>{{ session.subject_name_snapshot }} · {{ INTERVIEW_DIFFICULTY_LABELS[session.difficulty] }}难度</p>
              </div>
            </div>
            <div class="ir-header-right">
              <div class="ir-net" :class="{ offline: !online }">
                <span class="ir-dot" />
                <span>{{ online ? '在线' : '离线' }}</span>
              </div>
              <div class="ir-timer" title="总用时">
                <PortalIcon name="clock" />
                <span>{{ formatDuration(elapsedSeconds) }}</span>
              </div>
              <div class="ir-qcount">
                {{ session.phase === 'intro' ? '自我介绍' : `题目 ${currentDisplayOrder}/${session.question_count}` }}
              </div>
              <button type="button" class="ir-tts-toggle" :class="{ off: !ttsEnabled }" @click="toggleTts">
                <PortalIcon :name="ttsEnabled ? 'volume' : 'mute'" />
                <span>{{ ttsEnabled ? '语音播报' : '已静音' }}</span>
              </button>
              <button type="button" class="ir-end-btn" :disabled="finishing || sending" @click="showEndModal = true">
                {{ finishing ? '生成报告中…' : '结束面试' }}
              </button>
            </div>
          </div>

          <div class="ir-progress">
            <div class="ir-prog-item">
              <span class="lbl">进度</span>
              <strong>{{ session.answered_count }}/{{ session.question_count }}</strong>
            </div>
            <div class="ir-prog-track" role="progressbar" :aria-valuenow="progressPercent" aria-valuemin="0" aria-valuemax="100">
              <div class="ir-prog-fill" :style="{ width: `${progressPercent}%` }" />
            </div>
            <div class="ir-prog-item">
              <span class="lbl">评分方式</span>
              <strong style="color: #b8c2ff;">结束后统一评分</strong>
            </div>
            <div v-if="session.phase !== 'intro'" class="ir-prog-item">
              <span class="lbl">本题倒计时</span>
              <strong
                :class="remainingQuestionSeconds < 0 ? 'ir-qtimer-over' : remainingQuestionSeconds <= 60 ? 'ir-qtimer-warn' : ''"
              >
                {{ remainingQuestionSeconds >= 0 ? formatDuration(remainingQuestionSeconds) : `超时 ${formatDuration(-remainingQuestionSeconds)}` }}
              </strong>
            </div>
            <div class="ir-prog-item">
              <span class="ir-diff-tag" :class="session.difficulty">
                {{ INTERVIEW_DIFFICULTY_LABELS[session.difficulty] }}
              </span>
            </div>
          </div>
        </header>

        <section class="ir-chat" aria-label="面试对话区">
          <div ref="messagesEl" class="ir-messages">
            <div
              v-for="msg in messages"
              :key="msg.id"
              class="ir-msg"
              :class="msg.role"
              :data-item-order="msg.message_type === 'question' ? msg.item_order : undefined"
            >
              <div class="ir-avatar" aria-hidden="true">
                {{ msg.role === 'ai' ? 'AI' : account.displayName.slice(0, 1).toUpperCase() }}
              </div>
              <div class="ir-msg-body">
                <div class="ir-bubble">
                  <div v-if="msg.role === 'ai'" class="ir-bubble-head">
                    <span
                      class="ir-msg-tag"
                      :class="{
                        followup: msg.message_type === 'followup_question',
                        eval: msg.message_type === 'evaluation',
                      }"
                    >
                      {{ messageTag(msg) }}
                    </span>
                    <button
                      type="button"
                      class="ir-speak-btn"
                      :class="{ speaking: speakingMsgId === msg.id }"
                      :aria-label="speakingMsgId === msg.id ? '停止朗读' : '朗读此条消息'"
                      @click="speakMessage(msg, true)"
                    >
                      <PortalIcon :name="speakingMsgId === msg.id ? 'mute' : 'volume'" />
                    </button>
                  </div>
                  {{ msg.content }}
                </div>
                <div class="ir-msg-meta">
                  <span>{{ formatClock(msg.created_at) }}</span>
                </div>
              </div>
            </div>
          </div>

          <div v-if="sending" class="ir-loading" role="status">
            <span class="ir-spinner" />
            <span>{{ sendingStatusText }}</span>
          </div>

          <div v-if="finishing" class="ir-loading" role="status">
            <span class="ir-spinner" />
            <span>AI 正在对全部题目进行统一评分并生成综合评估报告，请稍候…</span>
          </div>

          <div v-if="isAllAnsweredWaitingScore && !finishing" class="ir-loading" role="status" style="justify-content: space-between; flex-wrap: wrap;">
            <span>全部 {{ session.question_count }} 道主面试题已作答完毕，点击即可统一评分并生成报告。</span>
            <button type="button" class="ir-end-btn" @click="confirmFinish">立即统一评分并出报告</button>
          </div>

          <div v-if="actionError" class="ir-error" role="alert">{{ actionError }}</div>
          <div v-if="voiceHint" class="ir-hint" role="status"><span>{{ voiceHint }}</span></div>

          <div class="ir-input-row" :class="{ recording: isRecording }">
            <textarea
              ref="textareaEl"
              v-model="draft"
              rows="1"
              maxlength="4000"
              :disabled="inputDisabled"
              :placeholder="phasePlaceholder"
              aria-label="输入你的回答"
              @input="autoResize"
              @keydown="handleKeydown"
            />
            <button
              type="button"
              class="ir-circle-btn ir-voice"
              :class="{ recording: isRecording }"
              :disabled="inputDisabled"
              :title="isRecording ? '点击停止语音输入' : '点击开始语音输入'"
              :aria-label="isRecording ? '停止语音输入' : '开始语音输入'"
              @click="toggleVoice"
            >
              <PortalIcon name="mic" />
            </button>
            <button
              type="button"
              class="ir-circle-btn ir-send"
              :disabled="inputDisabled || !draft.trim()"
              aria-label="发送回答"
              @click="submitAnswer"
            >
              <PortalIcon name="send" />
            </button>
          </div>

          <div class="ir-hint">
            <span>Enter 发送 · Shift + Enter 换行{{ isRecording ? ' · 正在录音中…' : '' }}</span>
            <span>{{ draft.length }} / 4000</span>
          </div>
        </section>
      </div>

      <aside class="ir-sidebar" aria-label="面试侧边栏">
        <div class="ir-panel">
          <div class="ir-panel-head">
            <span>面试题目</span>
            <button type="button" :aria-expanded="sidebarOpen" @click="sidebarOpen = !sidebarOpen">
              {{ sidebarOpen ? '▾' : '▸' }}
            </button>
          </div>
          <div v-show="sidebarOpen" class="ir-panel-body">
            <div class="ir-qlist">
              <button
                v-for="slot in sidebarSlots"
                :key="slot.order"
                type="button"
                class="ir-qitem"
                :class="{ current: slot.order === session.current_order && session.phase !== 'intro' }"
                :disabled="!slot.item?.prompt"
                @click="scrollToQuestion(slot.order)"
              >
                <span class="ir-qnum">{{ slot.order }}</span>
                <span class="ir-qtext">
                  {{ slot.item?.short_title ?? `第 ${slot.order} 题 · 待动态抽取` }}
                </span>
                <span class="ir-qscore" :class="slot.item?.status === 'answered' ? 'good' : slot.item?.status === 'followup' ? 'medium' : 'pending'">
                  {{ itemStatusText(slot.item) }}
                </span>
              </button>
            </div>
          </div>
        </div>

        <div class="ir-panel">
          <div class="ir-panel-head">
            <span>面试统计</span>
            <small style="color: rgba(255,255,255,0.45); font-weight: 400;">实时</small>
          </div>
          <div class="ir-panel-body">
            <div class="ir-stats-row">
              <div>
                <strong>{{ session.answered_count }}</strong>
                <span>已答主面试题</span>
              </div>
              <div>
                <strong>{{ session.question_count }}</strong>
                <span>总主面试题</span>
              </div>
              <div>
                <strong>{{ currentItem ? `${currentItem.followup_count}/2` : '--' }}</strong>
                <span>本题追问</span>
              </div>
              <div>
                <strong>{{ formatDuration(elapsedSeconds) }}</strong>
                <span>已用时</span>
              </div>
            </div>
          </div>
        </div>
      </aside>
    </div>

    <!-- Resume dialog -->
    <div v-if="showResumeModal && session" class="ir-overlay" role="dialog" aria-modal="true" aria-labelledby="resume-title">
      <div class="ir-dialog">
        <h2 id="resume-title">检测到未完成的面试</h2>
        <p>
          是否继续上次「{{ session.subject_name_snapshot }}」面试？<br>
          已完成 {{ session.answered_count }}/{{ session.question_count }} 题 · 用时 {{ formatDuration(elapsedSeconds) }}
        </p>
        <div class="ir-dialog-actions">
          <button type="button" class="confirm" @click="confirmResume">继续面试</button>
          <button type="button" class="danger" @click="restartFromResume">放弃并重开</button>
        </div>
      </div>
    </div>

    <!-- End confirmation dialog -->
    <div v-if="showEndModal && session" class="ir-overlay" role="dialog" aria-modal="true" aria-labelledby="end-title">
      <div class="ir-dialog">
        <h2 id="end-title">确定结束本次面试？</h2>
        <p v-if="session.answered_count > 0 || currentItem?.status === 'followup'">
          结束后 AI 将对已作答的主面试题统一进行评分并生成评估报告。
        </p>
        <p v-else>
          当前尚未完成任何主面试题作答，结束后本次面试将被放弃且不会扣减今日面试配额。
        </p>
        <div class="ir-dialog-actions">
          <button type="button" class="cancel" @click="showEndModal = false">继续作答</button>
          <button type="button" class="confirm" @click="confirmFinish">
            {{ session.answered_count > 0 || currentItem?.status === 'followup' ? '结束并统一评分' : '确认退出' }}
          </button>
        </div>
      </div>
    </div>

    <!-- Completion dialog -->
    <div v-if="showCompleteModal && session" class="ir-overlay" role="dialog" aria-modal="true" aria-labelledby="done-title">
      <div class="ir-dialog">
        <h2 id="done-title">模拟面试已完成</h2>
        <p>
          共完成 {{ session.answered_count }} 道题目，综合评分 {{ session.total_score ?? '--' }} / 100 分。<br>
          是否立即查看完整面试评估报告？
        </p>
        <div class="ir-dialog-actions">
          <button type="button" class="confirm" @click="router.replace(`/interview/report/${session.id}`)">
            查看面试报告
          </button>
          <button type="button" class="cancel" @click="router.replace('/interview/history')">
            返回面试记录
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
