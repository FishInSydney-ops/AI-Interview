<script setup lang="ts">
import { computed, ref } from 'vue'
import { ApiError } from '@yunshu/shared/api'
import { message, sessionEnded, useAccount } from '../account'
import { duration, getProgress, markEpisode, type Course, type LearningRoute, type Progress } from '../learning'
import PortalIcon from './PortalIcon.vue'

const props = defineProps<{ course: Course; order: number; path: LearningRoute }>()
const emit = defineEmits<{ progress: [data: Progress]; reload: [] }>()
const account = useAccount()
const loginLink = computed(() => ({ path: '/login', query: {
  redirect: '/routes', subject_id: props.path.subject_id, route_id: props.path.id,
} }))
const expanded = ref(false)
const busy = ref(false)
const error = ref('')
const unavailable = ref(false)
const failedCover = ref(false)
const completed = ref(new Set<number>())
const page = ref(1)
const pageSize = 40
const pages = computed(() => Math.ceil(props.course.total_episodes / pageSize))
const numbers = computed(() => {
  const start = (page.value - 1) * pageSize
  return Array.from({ length: Math.min(pageSize, props.course.total_episodes - start) }, (_, i) => start + i + 1)
})
const loggedIn = computed(() => account.student && props.course.completed_count !== undefined)
const finished = computed(() => props.course.completed_count === props.course.total_episodes)

function webLink(value: string | null) {
  if (!value) return
  try {
    const url = new URL(value)
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) return url
  } catch { return }
}
const cover = computed(() => {
  const url = webLink(props.course.cover_url)
  if (url?.hostname.endsWith('.hdslb.com')) url.protocol = 'https:'
  return url?.href
})
const link = computed(() => webLink(props.course.course_url))
const isBili = computed(() => /(^|\.)(bilibili\.com|b23\.tv)$/.test(link.value?.hostname ?? ''))

async function sync(number?: number) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  unavailable.value = false
  try {
    const result = number === undefined
      ? await getProgress(props.course.id)
      : await markEpisode(props.course.id, number, !completed.value.has(number))
    completed.value = new Set(result.completed_numbers)
    emit('progress', result)
    page.value = Math.min(page.value, Math.ceil(result.total_episodes / pageSize))
  } catch (cause) {
    if (sessionEnded(cause)) account.setStudent()
    unavailable.value = cause instanceof ApiError && [400, 403, 404].includes(cause.status)
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}

function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) void sync()
}
</script>

<template>
  <li class="route-course">
    <div class="course-row">
      <span class="course-order" :class="{ finished }">
        <PortalIcon v-if="finished" name="check" /><template v-else>{{ order }}</template>
      </span>
      <div class="course-cover">
        <PortalIcon name="play" />
        <img v-if="cover && !failedCover" :src="cover" alt="" referrerpolicy="no-referrer" loading="lazy" @error="failedCover = true">
      </div>
      <div class="course-info">
        <h4>{{ course.title }}</h4>
        <div class="course-meta">
          <span>{{ course.total_episodes }} 集</span>
          <span>{{ duration(course.duration_minutes) }}</span>
          <span v-if="course.subject_name">{{ course.subject_name }}</span>
        </div>
        <button v-if="loggedIn" class="progress-toggle" :aria-expanded="expanded" :disabled="busy"
          :aria-controls="'episodes-' + course.id" @click="toggle">
          <progress :value="course.completed_count" :max="course.total_episodes" aria-label="课程完成集数" />
          {{ finished ? '已完成' : '学习进度' }} {{ course.completed_count }} / {{ course.total_episodes }} 集
          <PortalIcon name="next" />
        </button>
        <RouterLink v-else class="progress-login" :to="loginLink">登录后记录学习进度 <PortalIcon name="arrow" /></RouterLink>
      </div>
      <a v-if="link" class="button course-link" :href="link.href" target="_blank" rel="noopener noreferrer">
        <PortalIcon name="play" />{{ isBili ? '去 B 站学习' : '去学习' }}<PortalIcon name="external" />
      </a>
      <span v-else>课程链接不可用</span>
    </div>
    <section v-if="expanded && loggedIn" :id="'episodes-' + course.id" class="episode-panel" :aria-busy="busy">
      <header>
        <strong>分集进度</strong>
        <span>点击集数标记完成，再次点击可撤销。播放进度不会自动同步。</span>
      </header>
      <p v-if="error" role="alert">{{ error }}
        <button @click="unavailable ? emit('reload') : sync()">重新加载</button>
      </p>
      <template v-else>
        <div v-if="pages > 1" class="episode-pages">
          <button :disabled="page <= 1 || busy" @click="page--">上一组</button>
          <span>第 {{ numbers[0] }}–{{ numbers[numbers.length - 1] }} 集</span>
          <button :disabled="page >= pages || busy" @click="page++">下一组</button>
        </div>
        <div class="episode-grid">
          <button v-for="n in numbers" :key="n" :aria-pressed="completed.has(n)" :disabled="busy"
            :aria-label="'第 ' + n + ' 集'" @click="sync(n)">
            <PortalIcon v-if="completed.has(n)" name="check" />{{ n }}
          </button>
        </div>
        <span role="status">{{ busy ? '正在同步学习进度…' : finished ? '已完成全部分集' : '已完成 ' + completed.size + ' 集' }}</span>
      </template>
    </section>
  </li>
</template>
