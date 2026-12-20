<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from '../account'
import { selectionId } from '../learning'
import {
  DIFFICULTY_LABELS, QUESTION_TYPE_LABELS,
  getQuestionBankSubjects, getQuestionDetail, getStageQuestions, getSubjectStages, optionLetter,
  type Difficulty, type QuestionBankStage, type QuestionBankSubject, type QuestionDetail,
  type QuestionSummary, type QuestionType,
} from '../practice'
import PortalIcon from '../components/PortalIcon.vue'
import '../styles/questions.css'

const route = useRoute()
const router = useRouter()

const subjects = ref<QuestionBankSubject[]>([])
const stages = ref<QuestionBankStage[]>([])
const questions = ref<QuestionSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 15

const loadingSubjects = ref(false)
const loadingStages = ref(false)
const loadingQuestions = ref(false)
const error = ref('')

const typeFilter = ref<QuestionType | ''>('')
const difficultyFilter = ref<Difficulty | ''>('')
const keywordInput = ref('')
const keyword = ref('')
const showAllStages = ref(false)

const detailDialog = ref<HTMLDialogElement>()
const detail = ref<QuestionDetail | null>(null)
const detailLoading = ref(false)
const detailError = ref('')

const activeSubjectId = computed(
  () => selectionId(route.query.subject_id)
    ?? subjects.value.find(item => item.question_count > 0)?.id
    ?? subjects.value[0]?.id,
)
const activeSubject = computed(() => subjects.value.find(item => item.id === activeSubjectId.value))
const activeStageId = computed(() => selectionId(route.query.stage_id))
const activeStage = computed(() => stages.value.find(item => item.id === activeStageId.value))
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))

let subjectAbort: AbortController | undefined
let stageAbort: AbortController | undefined
let questionAbort: AbortController | undefined
let detailAbort: AbortController | undefined

async function loadSubjects() {
  subjectAbort?.abort()
  const ctrl = new AbortController()
  subjectAbort = ctrl
  loadingSubjects.value = true
  error.value = ''
  try {
    subjects.value = (await getQuestionBankSubjects(ctrl.signal)).items
  } catch (cause) {
    if (!ctrl.signal.aborted) error.value = message(cause)
  } finally {
    if (!ctrl.signal.aborted) loadingSubjects.value = false
  }
}

async function loadStages(subjectId: number | undefined) {
  stageAbort?.abort()
  stages.value = []
  if (!subjectId) return
  const ctrl = new AbortController()
  stageAbort = ctrl
  loadingStages.value = true
  error.value = ''
  try {
    stages.value = (await getSubjectStages(subjectId, 1, 100, ctrl.signal, !showAllStages.value)).items
  } catch (cause) {
    if (!ctrl.signal.aborted) error.value = message(cause)
  } finally {
    if (!ctrl.signal.aborted) loadingStages.value = false
  }
}

async function loadQuestions(stageId: number | undefined, targetPage = 1) {
  questionAbort?.abort()
  questions.value = []
  total.value = 0
  if (!stageId) return
  const ctrl = new AbortController()
  questionAbort = ctrl
  loadingQuestions.value = true
  error.value = ''
  try {
    const res = await getStageQuestions(
      stageId,
      {
        question_type: typeFilter.value || undefined,
        difficulty: difficultyFilter.value || undefined,
        keyword: keyword.value || undefined,
        page: targetPage,
        page_size: pageSize,
      },
      ctrl.signal,
    )
    questions.value = res.items
    total.value = res.total
    page.value = res.page
  } catch (cause) {
    if (!ctrl.signal.aborted) error.value = message(cause)
  } finally {
    if (!ctrl.signal.aborted) loadingQuestions.value = false
  }
}

function selectSubject(subjectId: number) {
  typeFilter.value = ''
  difficultyFilter.value = ''
  keywordInput.value = ''
  keyword.value = ''
  showAllStages.value = false
  void router.replace({ path: '/questions', query: { subject_id: subjectId } })
}

function toggleStageScope() {
  showAllStages.value = !showAllStages.value
  void loadStages(activeSubjectId.value)
}

function openStage(stageId: number) {
  typeFilter.value = ''
  difficultyFilter.value = ''
  keywordInput.value = ''
  keyword.value = ''
  void router.replace({
    path: '/questions',
    query: { subject_id: activeSubjectId.value, stage_id: stageId },
  })
}

function backToStages() {
  void router.replace({
    path: '/questions',
    query: activeSubjectId.value ? { subject_id: activeSubjectId.value } : {},
  })
}

function setType(value: QuestionType | '') {
  typeFilter.value = value
  void loadQuestions(activeStageId.value, 1)
}

function setDifficulty(value: Difficulty | '') {
  difficultyFilter.value = difficultyFilter.value === value ? '' : value
  void loadQuestions(activeStageId.value, 1)
}

function applySearch() {
  keyword.value = keywordInput.value.trim()
  void loadQuestions(activeStageId.value, 1)
}

async function openDetail(questionId: number) {
  detailAbort?.abort()
  const ctrl = new AbortController()
  detailAbort = ctrl
  detail.value = null
  detailError.value = ''
  detailLoading.value = true
  detailDialog.value?.showModal()
  try {
    detail.value = await getQuestionDetail(questionId, ctrl.signal)
  } catch (cause) {
    if (!ctrl.signal.aborted) detailError.value = message(cause)
  } finally {
    if (!ctrl.signal.aborted) detailLoading.value = false
  }
}

function closeDetail() {
  detailAbort?.abort()
  detailDialog.value?.close()
}

function retry() {
  if (!subjects.value.length) void loadSubjects()
  else if (activeStageId.value) void loadQuestions(activeStageId.value, page.value)
  else void loadStages(activeSubjectId.value)
}

watch(activeSubjectId, id => {
  void loadStages(id)
}, { immediate: true })

watch(activeStageId, id => {
  if (id) void loadQuestions(id, 1)
  else {
    questions.value = []
    total.value = 0
  }
}, { immediate: true })

onMounted(loadSubjects)
onUnmounted(() => {
  subjectAbort?.abort()
  stageAbort?.abort()
  questionAbort?.abort()
  detailAbort?.abort()
})
</script>

<template>
  <div class="questions-page">
    <div class="qb-banner">
      <div class="wrap">
        <div>
          <nav aria-label="面包屑"><RouterLink to="/home">首页</RouterLink><PortalIcon name="next" />题库中心</nav>
          <h1>题库中心</h1>
          <p>按学科与阶段浏览题目、查看答案解析，或随时开启刷题练习。</p>
        </div>
        <RouterLink class="button" to="/practice?mode=random"><PortalIcon name="dice" />随机练习 10 题</RouterLink>
      </div>
    </div>

    <div class="wrap qb-body">
      <aside class="qb-sidebar" aria-label="学科分类">
        <h2>学科方向</h2>
        <p v-if="loadingSubjects && !subjects.length" role="status" style="color:var(--muted);font-size:13px">正在加载学科…</p>
        <div v-else class="qb-subjects">
          <button v-for="item in subjects" :key="item.id" type="button" :aria-pressed="activeSubjectId === item.id"
            @click="selectSubject(item.id)">
            <span class="subj-icon" aria-hidden="true">{{ item.icon || '📚' }}</span>
            <span class="subj-info">
              <strong>{{ item.name }}</strong>
              <small>{{ item.question_count }} 题 · {{ item.stage_count }} 阶段</small>
            </span>
          </button>
        </div>
      </aside>

      <section class="qb-main" aria-live="polite">
        <div v-if="error" class="qb-error" role="alert">
          <span>{{ error }}</span>
          <button class="qb-btn" type="button" @click="retry">重新加载</button>
        </div>

        <template v-if="!activeStageId">
          <div class="qb-card qb-head">
            <div>
              <h2>{{ activeSubject?.name ?? '选择学科' }}</h2>
              <p>{{ activeSubject?.description || '选择一个阶段查看题目，或直接开始 10 题专项练习。' }}</p>
            </div>
            <div class="qb-stage-actions">
              <span v-if="activeSubject" class="qb-count-pill">共 {{ activeSubject.question_count }} 道已上架题目</span>
              <button v-if="activeSubject" class="qb-btn" type="button" :disabled="loadingStages" @click="toggleStageScope">
                {{ showAllStages ? '仅看有题阶段' : '显示全部阶段' }}
              </button>
            </div>
          </div>

          <div v-if="loadingStages" class="qb-empty" role="status">正在加载阶段列表…</div>
          <div v-else-if="!stages.length" class="qb-empty">
            <PortalIcon name="book" />
            <span>{{ showAllStages ? '该学科暂无已开放的学习阶段' : '该学科暂无已上架题目' }}</span>
            <button v-if="!showAllStages && activeSubject?.stage_count" class="qb-btn" type="button" @click="toggleStageScope">
              查看全部阶段（{{ activeSubject.stage_count }}）
            </button>
          </div>
          <div v-else class="qb-stage-list">
            <article v-for="stage in stages" :key="stage.id" class="qb-stage-item">
              <div class="qb-stage-left">
                <span class="qb-stage-icon" aria-hidden="true">{{ stage.icon || '📖' }}</span>
                <div>
                  <h3>
                    {{ stage.name }}
                    <span v-if="stage.is_completed" class="qb-done-tag">已完成阶段</span>
                  </h3>
                  <div class="qb-stage-meta">
                    <span>共 {{ stage.question_count }} 题</span>
                    <span v-if="stage.objective_count">客观题 {{ stage.objective_count }}</span>
                    <span v-if="stage.short_answer_count">简答题 {{ stage.short_answer_count }}</span>
                  </div>
                </div>
              </div>
              <div class="qb-stage-actions">
                <button class="qb-btn" type="button" :disabled="!stage.question_count" @click="openStage(stage.id)">查看题目</button>
                <RouterLink v-if="stage.question_count" class="qb-btn primary"
                  :to="{ path: '/practice', query: { stage_id: stage.id } }">开始练习</RouterLink>
              </div>
            </article>
          </div>
        </template>

        <template v-else>
          <div class="qb-card qb-backbar">
            <div class="qb-back-left">
              <button class="qb-btn" type="button" @click="backToStages">← 返回阶段列表</button>
              <span>{{ activeSubject?.name }} / <strong>{{ activeStage?.name ?? '阶段题目' }}</strong></span>
            </div>
            <div class="qb-stage-actions">
              <RouterLink class="qb-btn" :to="{ path: '/practice', query: { stage_id: activeStageId, order: 'sequential' } }">顺序练习</RouterLink>
              <RouterLink class="qb-btn primary" :to="{ path: '/practice', query: { stage_id: activeStageId, order: 'random' } }">随机练习</RouterLink>
            </div>
          </div>

          <div class="qb-card qb-toolbar">
            <div class="qb-chips" role="group" aria-label="题型筛选">
              <button type="button" :aria-pressed="typeFilter === ''" @click="setType('')">全部</button>
              <button v-for="(label, key) in QUESTION_TYPE_LABELS" :key="key" type="button"
                :aria-pressed="typeFilter === key" @click="setType(key)">{{ label }}</button>
            </div>
            <div class="qb-chips" role="group" aria-label="难度筛选">
              <button v-for="(label, key) in DIFFICULTY_LABELS" :key="key" type="button"
                :aria-pressed="difficultyFilter === key" @click="setDifficulty(key)">{{ label }}</button>
            </div>
            <form class="qb-search" @submit.prevent="applySearch">
              <input v-model="keywordInput" maxlength="128" placeholder="搜索题干关键词…" aria-label="搜索题干关键词">
              <button class="qb-btn" type="submit">搜索</button>
            </form>
          </div>

          <div v-if="loadingQuestions" class="qb-empty" role="status">正在加载题目…</div>
          <div v-else-if="!questions.length" class="qb-empty">
            <PortalIcon name="book" />
            <span>暂无符合筛选条件的已上架题目</span>
          </div>
          <div v-else class="qb-qlist">
            <button v-for="(q, index) in questions" :key="q.id" type="button" class="qb-qcard" @click="openDetail(q.id)">
              <div class="qb-qtop">
                <div class="qb-qprompt">{{ (page - 1) * pageSize + index + 1 }}. {{ q.prompt }}</div>
                <div class="qb-badges">
                  <span class="qb-badge">{{ QUESTION_TYPE_LABELS[q.question_type] }}</span>
                  <span class="qb-badge" :class="q.difficulty">{{ DIFFICULTY_LABELS[q.difficulty] }}</span>
                </div>
              </div>
              <div class="qb-qfoot">
                <span v-for="tag in (q.tags || []).slice(0, 4)" :key="tag" class="qb-tag">{{ tag }}</span>
                <span class="qb-view-hint">查看答案与解析 →</span>
              </div>
            </button>
          </div>

          <div v-if="total > 0" class="qb-card qb-pagination">
            <span>共 {{ total }} 道题目 · 第 {{ page }} / {{ totalPages }} 页</span>
            <div>
              <button class="qb-btn" type="button" :disabled="loadingQuestions || page <= 1"
                @click="loadQuestions(activeStageId, page - 1)">上一页</button>
              <button class="qb-btn" type="button" :disabled="loadingQuestions || page >= totalPages"
                @click="loadQuestions(activeStageId, page + 1)">下一页</button>
            </div>
          </div>
        </template>
      </section>
    </div>

    <dialog ref="detailDialog" class="qb-dialog" aria-label="题目详情" @cancel.prevent="closeDetail">
      <header class="qb-dialog-head">
        <strong>题目详情</strong>
        <button class="qb-btn" type="button" @click="closeDetail">关闭</button>
      </header>
      <div class="qb-dialog-body">
        <p v-if="detailLoading" role="status" style="color:var(--muted)">正在加载题目详情…</p>
        <p v-else-if="detailError" class="qb-error" role="alert">{{ detailError }}</p>
        <template v-else-if="detail">
          <div class="qb-badges">
            <span class="qb-badge">{{ QUESTION_TYPE_LABELS[detail.question.question_type] }}</span>
            <span class="qb-badge" :class="detail.question.difficulty">{{ DIFFICULTY_LABELS[detail.question.difficulty] }}</span>
            <span class="qb-tag">{{ detail.question.subject_name }} / {{ detail.question.stage_name }}</span>
          </div>
          <p class="qb-detail-prompt">{{ detail.question.prompt }}</p>
          <ul v-if="detail.options.length" class="qb-detail-options">
            <li v-for="opt in detail.options" :key="opt.option_order" :class="{ correct: opt.is_correct }">
              <span class="opt-letter">{{ optionLetter(opt.option_order) }}.</span>
              <span>{{ opt.content }}<strong v-if="opt.is_correct">（正确答案）</strong></span>
            </li>
          </ul>
          <div v-if="detail.reference_answer" class="qb-detail-block">
            <h4>参考答案</h4>
            <div>{{ detail.reference_answer }}</div>
          </div>
          <div v-if="detail.explanation" class="qb-detail-block">
            <h4>答案解析</h4>
            <div>{{ detail.explanation }}</div>
          </div>
          <div v-if="detail.question.tags?.length" class="qb-chips">
            <span v-for="tag in detail.question.tags" :key="tag" class="qb-tag">{{ tag }}</span>
          </div>
        </template>
      </div>
      <footer class="qb-dialog-foot">
        <RouterLink v-if="detail" class="qb-btn primary"
          :to="{ path: '/practice', query: { stage_id: detail.question.stage_id } }">练习本阶段</RouterLink>
        <button class="qb-btn" type="button" @click="closeDetail">关闭</button>
      </footer>
    </dialog>
  </div>
</template>
