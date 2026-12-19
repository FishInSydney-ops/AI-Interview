<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ApiError } from '@yunshu/shared/api'
import { useRoute, useRouter } from 'vue-router'
import { message, useAccount } from '../account'
import {
  duration, getRouteDetail, getRoutes, getSubjects, selectionId,
  type LearningRoute, type Progress, type RouteDetail, type Subject,
} from '../learning'
import PortalIcon from '../components/PortalIcon.vue'
import RouteCourse from '../components/RouteCourse.vue'
import '../styles/learning.css'

const route = useRoute()
const router = useRouter()
const account = useAccount()
const subjects = ref<Subject[]>([])
const routes = ref<LearningRoute[]>([])
const detail = ref<RouteDetail>()
const loading = ref(false)
const error = ref('')
const syncFailed = ref(false)
const panel = ref<HTMLElement>()
const selected = computed(() => subjects.value.find(item => item.id === selectionId(route.query.subject_id)))
const selectedRoute = computed(() => detail.value?.route.id ?? selectionId(route.query.route_id) ?? routes.value[0]?.id)
const courses = computed(() => detail.value?.courses ?? [])
const completed = computed(() => courses.value.filter(c => c.completed_count === c.total_episodes).length)
const totalTime = computed(() => {
  const known = courses.value.flatMap(c => c.duration_minutes === null ? [] : [c.duration_minutes])
  if (!known.length) return '时长未录入'
  return (known.length < courses.value.length ? '至少 ' : '') + duration(known.reduce((a, b) => a + b, 0))
})
const icons = [
  [/大模型/, 'layers'], [/机器人|嵌入式/, 'bot'], [/智能体/, 'spark'], [/测试/, 'test'],
  [/视觉|设计/, 'pen'], [/视频|短剧/, 'play'], [/运维/, 'cloud'], [/开发/, 'chip'],
] as const
function symbol(name: string) {
  return icons.find(([pattern]) => pattern.test(name))?.[1] ?? 'book'
}

let controller: AbortController | undefined
let interval: number
let progressRevision = 0

async function load(background = false) {
  if (background && (document.hidden || controller)) return
  controller?.abort()
  const current = new AbortController()
  controller = current
  const signal = AbortSignal.any([current.signal, AbortSignal.timeout(15000)])
  const subjectId = selectionId(route.query.subject_id)
  const routeId = selectionId(route.query.route_id)
  if (!background || error.value) {
    loading.value = true
    error.value = ''
    syncFailed.value = false
    detail.value = undefined
    if (routes.value[0]?.subject_id !== subjectId) routes.value = []
  }
  try {
    const catalog = await getSubjects(signal)
    if (current.signal.aborted) return
    // 其他模块仍可使用全部学科；学习路线页只展示有公开路线的方向。
    subjects.value = catalog.filter(item => item.route_count > 0)
    syncFailed.value = false
    if (!subjectId || !selected.value) {
      routes.value = []
      detail.value = undefined
      return
    }
    const rows = await getRoutes(subjectId, signal)
    if (current.signal.aborted) return
    routes.value = rows
    // 管理员可能在读取学科和路线之间调整了启用状态。
    selected.value.route_count = rows.length
    if (!rows.length) {
      subjects.value = subjects.value.filter(item => item.id !== subjectId)
      detail.value = undefined
      return
    }
    const active = rows.find(item => item.id === routeId) ?? rows[0]
    if (detail.value && detail.value.route.id !== active.id) {
      detail.value = undefined
      loading.value = true
    }
    const revision = progressRevision
    const result = await getRouteDetail(active.id, signal)
    if (current.signal.aborted) return
    // 后台刷新期间刚保存的分集进度不能被较早发出的请求覆盖。
    if (revision === progressRevision || detail.value?.route.id !== active.id) detail.value = result
  } catch (cause) {
    if (current.signal.aborted) return
    if (background && !loading.value && !(cause instanceof ApiError && [401, 403, 404].includes(cause.status))) {
      syncFailed.value = true
    } else {
      syncFailed.value = false
      detail.value = undefined
      error.value = message(cause)
    }
  } finally {
    if (!current.signal.aborted) {
      controller = undefined
      loading.value = false
      if (!background && subjectId) {
        await nextTick()
        if (panel.value && panel.value.getBoundingClientRect().top > innerHeight * 0.65) {
          panel.value.scrollIntoView({ block: 'start' })
        }
      }
    }
  }
}

function refresh() {
  void load(true)
}
watch(() => [route.query.subject_id, route.query.route_id], () => load(), { immediate: true })
onMounted(() => {
  window.addEventListener('focus', refresh)
  window.addEventListener('online', refresh)
  document.addEventListener('visibilitychange', refresh)
  interval = window.setInterval(refresh, 30000)
})
onUnmounted(() => {
  controller?.abort()
  window.clearInterval(interval)
  window.removeEventListener('focus', refresh)
  window.removeEventListener('online', refresh)
  document.removeEventListener('visibilitychange', refresh)
})

function choose(subjectId: number, routeId?: number) {
  if (subjectId === selected.value?.id && routeId === selectionId(route.query.route_id)) {
    panel.value?.scrollIntoView({ block: 'start' })
    return
  }
  router.replace({ path: '/routes', query: { subject_id: subjectId, route_id: routeId } })
}
function updateProgress(progress: Progress) {
  const course = courses.value.find(c => c.id === progress.course_id)
  if (course) {
    progressRevision++
    course.completed_count = progress.completed_count
    course.total_episodes = progress.total_episodes
  }
}
</script>

<template>
  <div class="learning">
    <div class="learning-banner">
      <div class="wrap">
        <div>
          <nav aria-label="面包屑"><RouterLink to="/home">首页</RouterLink><PortalIcon name="next" />学习路线</nav>
          <h1>学习路线</h1>
          <p>选择学科方向，按顺序学习课程，逐集记录进度。</p>
        </div>
        <svg class="map-art" viewBox="0 0 350 160" fill="none" aria-hidden="true">
          <path d="M8 98Q68 8 169 70T337 46" stroke="#fff" stroke-opacity=".5" stroke-dasharray="4 7" stroke-width="2"/>
          <g transform="rotate(-9 176 90)">
            <path d="m61 127 35-82 50 21 67-20 51 22 24 75-72-20-68 19-87-15Z" fill="#33269f" opacity=".24"/>
            <path d="m61 118 35-82 50 21 67-20 51 22 24 75-72-20-68 19-87-15Z" fill="#fff"/>
            <path d="m146 57 67-20 3 77-68 19Z" fill="#dce6ff"/>
            <path d="m92 103 24-41 26 10m10 43 23-39 29-10m27 10 32 37" stroke="#9cbbff" stroke-width="7"/>
            <path d="M109 94q76 38 68-1t56-6" stroke="#7865e5" stroke-width="4" stroke-linecap="round" stroke-dasharray="3 8"/>
            <circle cx="109" cy="94" r="7" fill="#1cc5b3" stroke="white" stroke-width="3"/>
          </g>
          <path d="M228 77c-6-6-25-26-25-40a25 25 0 1 1 50 0c0 14-19 34-25 40Z" fill="#ffb461"/>
          <circle cx="228" cy="37" r="10" fill="#fff"/>
          <path d="m66 35 3 9 9 3-9 3-3 9-3-9-9-3 9-3Zm232 42 2 7 7 2-7 2-2 7-2-7-7-2 7-2Z" fill="white"/>
        </svg>
      </div>
    </div>
    <div class="wrap learning-content">
      <h2>选择学科方向</h2>
      <p v-if="syncFailed" class="sync-warning" role="status">
        路线更新失败，当前显示上次加载的内容。<button @click="load()">重新加载</button>
      </p>
      <div v-if="subjects.length" class="subject-grid">
        <button v-for="item in subjects" :key="item.id" type="button" :aria-pressed="selected?.id === item.id"
          :style="{ '--subject': item.theme_color }" @click="choose(item.id)">
          <span class="subject-symbol" aria-hidden="true">
            <template v-if="item.icon && item.icon !== '📚'">{{ item.icon }}</template>
            <PortalIcon v-else :name="symbol(item.name)" />
          </span>
          <span><strong>{{ item.name }}</strong><small>{{ item.route_count }} 条学习路线</small></span>
          <PortalIcon v-if="selected?.id === item.id" name="check" class="selected-check" />
        </button>
      </div>
      <section ref="panel" class="learning-panel" aria-label="路线详情" :aria-busy="loading">
        <div v-if="routes.length > 1 || (error && routes.length)" class="route-switch">
          <button v-for="item in routes" :key="item.id" :aria-pressed="selectedRoute === item.id"
            @click="choose(item.subject_id, item.id)">{{ item.name }}</button>
        </div>
        <div v-if="error" class="learning-empty" role="alert">
          {{ error }} <button class="button primary" @click="load()">重新加载</button>
        </div>
        <div v-else-if="loading" class="learning-empty" role="status">正在加载学习路线…</div>
        <div v-else-if="!detail" class="learning-empty" role="status">
          <PortalIcon name="map" />
          {{ !subjects.length ? '暂无已开放的学习路线' : route.query.subject_id ? '该方向暂无可用路线，请选择其他学科' : '请选择一个学科方向' }}
        </div>
        <template v-else>
          <div class="route-summary">
            <div class="route-heading">
              <h2>{{ detail.route.name }}</h2>
              <span v-if="detail.route.target_audience">适合 {{ detail.route.target_audience }}</span>
              <span v-if="detail.route.education_requirement">学历要求 · {{ detail.route.education_requirement }}</span>
            </div>
            <p v-if="detail.route.description">{{ detail.route.description }}</p>
            <div class="route-metrics">
              <span><PortalIcon name="book" />共 {{ courses.length }} 门课程</span>
              <span v-if="courses.length"><PortalIcon name="clock" />{{ totalTime }}</span>
              <span v-if="account.student && courses.length && courses[0]?.completed_count !== undefined">
                <PortalIcon name="check" />已完成 {{ completed }} / {{ courses.length }} 门
              </span>
            </div>
          </div>
          <div v-if="!courses.length" class="learning-empty">课程筹备中，敬请期待</div>
          <section v-else class="course-panel">
            <header><h3>路线课程</h3><span>建议按以下顺序学习</span></header>
            <ol>
              <RouteCourse v-for="(course, index) in courses" :key="course.id" :course="course"
                :order="index + 1" :path="detail.route" @progress="updateProgress" @reload="load()" />
            </ol>
          </section>
        </template>
      </section>
    </div>
  </div>
</template>
