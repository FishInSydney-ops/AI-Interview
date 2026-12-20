<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { message, sessionEnded, useAccount } from '../account'
import {
  DIFFICULTY_LABELS, MISTAKE_LEVEL_LABELS, QUESTION_TYPE_LABELS,
  getMistakes, getQuestionBankSubjects, optionLetter, removeMistake,
  type MistakeItem, type MistakeLevel, type MistakeStatus, type QuestionBankSubject,
  type QuestionType,
} from '../practice'
import PortalIcon from '../components/PortalIcon.vue'
import '../styles/mistakes.css'

const account = useAccount()
const router = useRouter()

const subjects = ref<QuestionBankSubject[]>([])
const items = ref<MistakeItem[]>([])
const total = ref(0)
const pendingReviewable = ref(0)
const page = ref(1)
const pageSize = 15

const statusFilter = ref<MistakeStatus | ''>('')
const levelFilter = ref<MistakeLevel | ''>('')
const subjectFilter = ref<number | ''>('')
const typeFilter = ref<QuestionType | ''>('')
const keywordInput = ref('')
const keyword = ref('')

const loading = ref(false)
const error = ref('')
const notice = ref('')
const expandedIds = ref(new Set<number>())

const removeDialog = ref<HTMLDialogElement>()
const removingTarget = ref<MistakeItem | null>(null)
const removing = ref(false)
const removeError = ref('')

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const hasFilters = computed(() => Boolean(
  statusFilter.value || levelFilter.value || subjectFilter.value || typeFilter.value || keyword.value,
))

let listAbort: AbortController | undefined
let subjectAbort: AbortController | undefined

async function loadSubjects() {
  subjectAbort?.abort()
  const ctrl = new AbortController()
  subjectAbort = ctrl
  try {
    subjects.value = (await getQuestionBankSubjects(ctrl.signal)).items
  } catch {
    // 学科筛选项失败不阻断错题列表展示。
  }
}

async function loadMistakes(targetPage = page.value) {
  if (!account.student) {
    items.value = []
    total.value = 0
    pendingReviewable.value = 0
    return
  }
  listAbort?.abort()
  const ctrl = new AbortController()
  listAbort = ctrl
  loading.value = true
  error.value = ''
  try {
    const res = await getMistakes(
      {
        status: statusFilter.value,
        level: levelFilter.value,
        subject_id: subjectFilter.value,
        question_type: typeFilter.value,
        keyword: keyword.value,
        page: targetPage,
        page_size: pageSize,
      },
      ctrl.signal,
    )
    const lastPage = Math.max(1, Math.ceil(res.total / pageSize))
    if (!res.items.length && targetPage > lastPage) {
      await loadMistakes(lastPage)
      return
    }
    items.value = res.items
    total.value = res.total
    page.value = res.page
    pendingReviewable.value = res.pending_reviewable_count
  } catch (cause) {
    if (ctrl.signal.aborted) return
    if (sessionEnded(cause)) {
      account.setStudent()
      return
    }
    error.value = message(cause)
  } finally {
    if (!ctrl.signal.aborted) loading.value = false
  }
}

function setStatus(value: MistakeStatus | '') {
  statusFilter.value = value
  notice.value = ''
  void loadMistakes(1)
}

function applyFilter() {
  keyword.value = keywordInput.value.trim()
  notice.value = ''
  void loadMistakes(1)
}

function resetFilters() {
  statusFilter.value = ''
  levelFilter.value = ''
  subjectFilter.value = ''
  typeFilter.value = ''
  keywordInput.value = ''
  keyword.value = ''
  notice.value = ''
  void loadMistakes(1)
}

function toggleExpand(questionId: number) {
  const next = new Set(expandedIds.value)
  if (next.has(questionId)) next.delete(questionId)
  else next.add(questionId)
  expandedIds.value = next
}

function startReview() {
  if (!pendingReviewable.value) return
  void router.push({ path: '/practice', query: { mode: 'mistake' } })
}

function openRemove(item: MistakeItem) {
  removingTarget.value = item
  removeError.value = ''
  removeDialog.value?.showModal()
}

async function confirmRemove() {
  const target = removingTarget.value
  if (!target || removing.value) return
  removing.value = true
  removeError.value = ''
  try {
    await removeMistake(target.question_id)
    removeDialog.value?.close()
    removingTarget.value = null
    notice.value = '已移除该错题。如果后续再次答错，它会自动回到错题本。'
    await loadMistakes(page.value)
  } catch (cause) {
    if (sessionEnded(cause)) {
      removeDialog.value?.close()
      account.setStudent()
      return
    }
    removeError.value = message(cause)
  } finally {
    removing.value = false
  }
}

function formatTime(value: string) {
  return value.slice(0, 16).replace('T', ' ')
}

watch(() => account.student?.id, id => {
  if (id) {
    void loadSubjects()
    void loadMistakes(1)
  } else {
    items.value = []
    total.value = 0
    pendingReviewable.value = 0
  }
}, { immediate: true })

onUnmounted(() => {
  listAbort?.abort()
  subjectAbort?.abort()
})
</script>

<template>
  <div class="mistakes-page">
    <div class="mk-banner">
      <div class="wrap">
        <div>
          <nav aria-label="面包屑"><RouterLink to="/home">首页</RouterLink><PortalIcon name="next" />我的错题</nav>
          <h1>我的错题</h1>
          <p>回顾历史作答快照与解析，连续答对 3 次自动掌握。</p>
        </div>
        <button v-if="account.student" class="mk-review-btn" type="button"
          :disabled="!pendingReviewable || loading" @click="startReview">
          <PortalIcon name="play" />
          {{ pendingReviewable ? `开始错题复习（最多 ${Math.min(10, pendingReviewable)} 题）` : '暂无待复习错题' }}
        </button>
      </div>
    </div>

    <div class="wrap mk-body">
      <div v-if="!account.student" class="mk-card mk-center">
        <PortalIcon name="book" />
        <h2>登录后查看我的错题</h2>
        <p>刷题答错或简答题未达 6 分的题目会自动归集到这里，支持筛选回顾、重做与移除。</p>
        <div class="mk-actions">
          <RouterLink class="mk-btn primary" :to="{ path: '/login', query: { redirect: '/mistakes' } }">立即登录</RouterLink>
          <RouterLink class="mk-btn" to="/questions">先逛逛题库</RouterLink>
        </div>
      </div>

      <template v-else>
        <div v-if="notice" class="mk-notice" role="status">{{ notice }}</div>
        <div v-if="error" class="mk-error" role="alert">
          <span>{{ error }}</span>
          <button class="mk-btn" type="button" @click="loadMistakes(page)">重新加载</button>
        </div>

        <section class="mk-card mk-toolbar" aria-label="错题筛选">
          <div class="mk-seg" role="group" aria-label="掌握状态">
            <button type="button" :aria-pressed="statusFilter === ''" @click="setStatus('')">全部</button>
            <button type="button" :aria-pressed="statusFilter === 'pending'" @click="setStatus('pending')">待复习</button>
            <button type="button" :aria-pressed="statusFilter === 'mastered'" @click="setStatus('mastered')">已掌握</button>
          </div>
          <div class="mk-filters">
            <select v-model="levelFilter" aria-label="错题等级" @change="applyFilter">
              <option value="">全部等级</option>
              <option value="frequent">高频易错（≥3次）</option>
              <option value="repeated">多次错误（2次）</option>
              <option value="occasional">偶尔错误（1次）</option>
            </select>
            <select v-model="subjectFilter" aria-label="学科筛选" @change="applyFilter">
              <option value="">全部学科</option>
              <option v-for="subj in subjects" :key="subj.id" :value="subj.id">{{ subj.name }}</option>
            </select>
            <select v-model="typeFilter" aria-label="题型筛选" @change="applyFilter">
              <option value="">全部题型</option>
              <option v-for="(label, key) in QUESTION_TYPE_LABELS" :key="key" :value="key">{{ label }}</option>
            </select>
            <form class="mk-search" @submit.prevent="applyFilter">
              <input v-model="keywordInput" maxlength="128" placeholder="搜索题干关键词…" aria-label="搜索题干关键词">
              <button class="mk-btn" type="submit">搜索</button>
            </form>
          </div>
        </section>

        <div v-if="loading" class="mk-card mk-center" role="status">正在加载错题…</div>
        <div v-else-if="!items.length" class="mk-card mk-center">
          <PortalIcon name="check" />
          <h2>{{ hasFilters ? '没有符合筛选条件的错题' : '当前暂无错题记录' }}</h2>
          <p>{{ hasFilters ? '可以尝试放宽筛选条件查看全部错题。' : '去题库或刷题练习中做几道题吧，答错的题目会自动汇总到这里。' }}</p>
          <div class="mk-actions">
            <button v-if="hasFilters" class="mk-btn" type="button" @click="resetFilters">清空筛选</button>
            <RouterLink class="mk-btn primary" to="/practice?mode=random">去刷题练习</RouterLink>
          </div>
        </div>

        <div v-else class="mk-list">
          <article v-for="item in items" :key="item.question_id" class="mk-item"
            :class="[item.mastered ? 'mastered' : item.level]">
            <header class="mk-item-top">
              <div class="mk-badges">
                <span class="mk-badge">{{ QUESTION_TYPE_LABELS[item.last_wrong.question_type_snapshot] }}</span>
                <span v-if="item.difficulty" class="mk-badge" :class="item.difficulty">
                  {{ DIFFICULTY_LABELS[item.difficulty] }}
                </span>
                <span class="mk-badge" :class="item.level">
                  错 {{ item.error_count }} 次 · {{ MISTAKE_LEVEL_LABELS[item.level] }}
                </span>
                <span v-if="item.subject_name || item.stage_name" class="mk-badge muted">
                  {{ [item.subject_name, item.stage_name].filter(Boolean).join(' / ') }}
                </span>
              </div>
              <time class="mk-time">最近出错 {{ formatTime(item.last_wrong_at) }}</time>
            </header>

            <p class="mk-prompt">{{ item.last_wrong.prompt_snapshot }}</p>

            <div class="mk-progress">
              <span class="mk-dots" aria-hidden="true">
                <i v-for="step in 3" :key="step" :class="{ filled: item.consecutive_correct >= step }" />
              </span>
              <strong v-if="item.mastered" class="mastered-text">已掌握（连续答对 3 次）</strong>
              <span v-else>掌握进度：连续答对 {{ item.consecutive_correct }} / 3 次</span>
            </div>

            <div v-if="expandedIds.has(item.question_id)" class="mk-detail">
              <ul v-if="item.last_wrong.options.length" class="mk-options">
                <li v-for="opt in item.last_wrong.options" :key="opt.option_order"
                  :class="{
                    correct: opt.is_correct_snapshot,
                    wrong: opt.is_selected && !opt.is_correct_snapshot,
                  }">
                  <strong>{{ optionLetter(opt.option_order) }}.</strong>
                  <span>
                    {{ opt.content_snapshot }}
                    <strong v-if="opt.is_correct_snapshot">（正确答案）</strong>
                    <strong v-else-if="opt.is_selected">（上次错选）</strong>
                  </span>
                </li>
              </ul>

              <template v-else>
                <div v-if="item.last_wrong.submitted_answer" class="mk-block">
                  <h4>上次作答<template v-if="item.last_wrong.ai_score !== null">（AI 评分 {{ item.last_wrong.ai_score }} / 10 分）</template></h4>
                  <div>{{ item.last_wrong.submitted_answer }}</div>
                </div>
                <div v-if="item.last_wrong.ai_feedback" class="mk-block">
                  <h4>AI 评语</h4>
                  <div>{{ item.last_wrong.ai_feedback }}</div>
                </div>
                <div v-if="item.last_wrong.ai_key_points?.length" class="mk-block">
                  <h4>核心要点</h4>
                  <div class="mk-points">
                    <span v-for="pt in item.last_wrong.ai_key_points" :key="pt">{{ pt }}</span>
                  </div>
                </div>
                <div v-if="item.last_wrong.reference_answer_snapshot" class="mk-block">
                  <h4>参考答案</h4>
                  <div>{{ item.last_wrong.reference_answer_snapshot }}</div>
                </div>
              </template>

              <div v-if="item.last_wrong.explanation_snapshot" class="mk-block">
                <h4>答案解析</h4>
                <div>{{ item.last_wrong.explanation_snapshot }}</div>
              </div>
              <p v-if="!item.last_wrong.explanation_snapshot && !item.last_wrong.options.length && !item.last_wrong.reference_answer_snapshot"
                style="color:var(--muted);font-size:13px">暂无解析快照</p>
            </div>

            <footer class="mk-foot">
              <div class="mk-actions">
                <button class="mk-btn" type="button" :aria-expanded="expandedIds.has(item.question_id)"
                  @click="toggleExpand(item.question_id)">
                  {{ expandedIds.has(item.question_id) ? '收起上次作答与解析' : '查看上次作答与解析' }}
                </button>
              </div>
              <div class="mk-actions">
                <RouterLink v-if="item.available" class="mk-btn primary"
                  :to="{ path: '/practice', query: { mode: 'mistake', question_id: item.question_id } }">
                  重做本题
                </RouterLink>
                <span v-else class="mk-unavailable">题目已下架，暂不可重做</span>
                <button class="mk-btn danger" type="button" @click="openRemove(item)">移除错题</button>
              </div>
            </footer>
          </article>
        </div>

        <nav v-if="total > 0" class="mk-card mk-pagination" aria-label="错题分页">
          <span>共 {{ total }} 道错题 · 第 {{ page }} / {{ totalPages }} 页</span>
          <div>
            <button class="mk-btn" type="button" :disabled="loading || page <= 1" @click="loadMistakes(page - 1)">上一页</button>
            <button class="mk-btn" type="button" :disabled="loading || page >= totalPages" @click="loadMistakes(page + 1)">下一页</button>
          </div>
        </nav>
      </template>
    </div>

    <dialog ref="removeDialog" class="mk-dialog" aria-labelledby="remove-mistake-title">
      <h2 id="remove-mistake-title">确认移除该错题？</h2>
      <p>移除后不再出现在错题本与错题复习中；历史作答记录仍会保留，若后续再次答错，该题会自动回归错题本。</p>
      <p v-if="removeError" style="color:#a72540;margin-top:8px" role="alert">{{ removeError }}</p>
      <div class="mk-actions">
        <button class="mk-btn" type="button" :disabled="removing" @click="removeDialog?.close()">取消</button>
        <button class="mk-btn danger" type="button" :disabled="removing" @click="confirmRemove">
          {{ removing ? '移除中…' : '确认移除' }}
        </button>
      </div>
    </dialog>
  </div>
</template>
