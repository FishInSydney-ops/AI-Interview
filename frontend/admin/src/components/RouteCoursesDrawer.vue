<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElDrawer, ElMessage, ElMessageBox } from 'element-plus'
import 'element-plus/es/components/drawer/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import { routesApi, type CourseOption, type CourseScope, type RouteCourse, type RouteInfo } from '../api/routes'

const props = defineProps<{
  route: RouteInfo
  mode: 'manage' | 'overview' | 'learner'
  subjectName?: string
  editable: boolean
}>()
const emit = defineEmits<{ close: []; saved: [] }>()
const open = ref(true)
const courses = ref<RouteCourse[]>([])
const savedIds = ref<number[]>([])
const stamp = ref('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const options = ref<CourseOption[]>([])
const optionsLoading = ref(false)
const optionsError = ref('')
const scope = ref<CourseScope>('subject')
const keyword = ref('')
const appliedKeyword = ref('')
const page = ref(1)
const total = ref(0)
const pageSize = 20
const editing = computed(() => props.editable && props.mode === 'manage')
const drawerTitle = computed(() => props.route.name + ' · ' + {
  manage: '课程顺序', overview: '路线预览', learner: '学员预览',
}[props.mode])
const selectedIds = computed(() => new Set(courses.value.map(course => course.course_id)))
const visibleCourses = computed(() => props.mode === 'learner'
  ? courses.value.filter(course => course.available && course.status === 'published')
  : courses.value)
const duration = computed(() => {
  const available = courses.value.filter(course => course.available)
  const recorded = available.filter(course => course.duration_minutes !== null)
  const minutes = recorded.reduce((sum, course) => sum + (course.duration_minutes ?? 0), 0)
  if (!available.length) return '0 分钟'
  if (!recorded.length) return '未录入'
  return recorded.length < available.length ? `至少 ${minutes} 分钟` : `${minutes} 分钟`
})
const dirty = computed(() => courses.value.length !== savedIds.value.length
  || courses.value.some((course, index) => course.course_id !== savedIds.value[index]))
const failure = (reason: unknown) => reason instanceof Error ? reason.message : '操作失败，请重试'

function acceptSelection(result: Awaited<ReturnType<typeof routesApi.courses>>) {
  courses.value = result.courses
  savedIds.value = result.courses.map(course => course.course_id)
  stamp.value = result.updated_at
}

async function load() {
  if (loading.value || saving.value) return
  if (dirty.value) {
    try {
      await ElMessageBox.confirm('重新加载将放弃尚未保存的课程调整。', '重新加载课程', {
        confirmButtonText: '重新加载', cancelButtonText: '继续编辑',
      })
    } catch {
      return
    }
  }
  loading.value = true
  error.value = ''
  try {
    acceptSelection(await routesApi.courses(props.route.id))
    if (editing.value) void loadOptions(page.value)
  } catch (reason) {
    error.value = failure(reason)
  } finally {
    loading.value = false
  }
}

async function loadOptions(target: number) {
  if (optionsLoading.value) return
  optionsLoading.value = true
  optionsError.value = ''
  options.value = []
  try {
    const result = await routesApi.options(props.route.subject_id, scope.value, appliedKeyword.value, target)
    options.value = result.items
    page.value = result.page
    total.value = result.total
  } catch (reason) {
    optionsError.value = failure(reason)
    total.value = 0
  } finally {
    optionsLoading.value = false
  }
}

function search() {
  if (optionsLoading.value) return
  appliedKeyword.value = keyword.value.trim()
  void loadOptions(1)
}

function add(option: CourseOption) {
  if (!selectedIds.value.has(option.course_id)) {
    courses.value.push({ ...option, sort_order: courses.value.length + 1, available: true })
  }
}

function move(index: number, direction: -1 | 1) {
  const adjacent = index + direction
  if (adjacent < 0 || adjacent >= courses.value.length) return
  const current = courses.value[index]
  courses.value[index] = courses.value[adjacent]
  courses.value[adjacent] = current
}

async function save() {
  if (!dirty.value || saving.value) return
  saving.value = true
  error.value = ''
  try {
    acceptSelection(await routesApi.replace(props.route.id, courses.value, stamp.value))
    ElMessage.success('课程顺序已保存')
    emit('saved')
  } catch (reason) {
    error.value = failure(reason)
  } finally {
    saving.value = false
  }
}

async function beforeClose(done: () => void) {
  if (saving.value) return
  if (dirty.value) {
    try {
      await ElMessageBox.confirm('关闭将放弃尚未保存的课程调整。', '放弃本次调整？', {
        confirmButtonText: '放弃调整', cancelButtonText: '继续编辑',
      })
    } catch {
      return
    }
  }
  done()
}

function courseLink(course: CourseOption) {
  return course.course_url && /^https?:\/\//i.test(course.course_url) ? course.course_url : undefined
}

onMounted(load)
</script>

<template>
  <ElDrawer v-model="open" :title="drawerTitle"
    size="min(830px, 96vw)" :before-close="beforeClose" :close-on-click-modal="false" @closed="emit('close')">
    <section class="course-drawer">
      <p v-if="mode === 'learner'" class="muted">{{ route.is_enabled ? '按学员可见规则预览已上架课程。' : '路线已禁用，学员当前不可见。下方为启用后的课程预览。' }}</p>
      <p v-if="route.description && mode !== 'manage'" class="description">{{ route.description }}</p>
      <dl v-if="mode === 'overview'" class="overview">
        <div><dt>归属学科</dt><dd>{{ subjectName }}</dd></div>
        <div><dt>适用人群</dt><dd>{{ route.target_audience || '未填写' }}</dd></div>
        <div><dt>学历要求</dt><dd>{{ route.education_requirement || '未填写' }}</dd></div>
        <div><dt>课程总数</dt><dd>{{ stamp ? courses.length + ' 门' : '—' }}</dd></div>
        <div><dt>课程总时长</dt><dd>{{ stamp ? duration : '—' }}</dd></div>
      </dl>
      <p v-if="mode === 'overview'" class="muted">课程总数按已编排课程统计；总时长只计入可用且已录入时长的课程。</p>
      <p v-if="editing" class="muted">可先编排未上架课程；学员只看得到已上架且未删除的课程。</p>
      <p v-if="error" class="error" role="alert">{{ error }} <button :disabled="saving" @click="load">重新加载</button></p>
      <p v-if="loading" class="muted" role="status">正在加载课程…</p>
      <template v-else-if="stamp">
        <div class="section-heading"><h3>{{ mode === 'learner' ? '学员可见课程' : '已编排课程' }}（{{ visibleCourses.length }}）</h3>
          <small v-if="dirty" class="muted">尚未保存</small>
        </div>
        <p v-if="!visibleCourses.length" class="empty">{{ mode === 'learner' ? '暂无学员可见课程。' : '尚未添加课程。' }}</p>
        <ol v-else class="course-list">
          <li v-for="(course, index) in visibleCourses" :key="course.course_id">
            <span class="position" aria-hidden="true">{{ index + 1 }}</span>
            <div class="course-title">
              <a v-if="mode === 'learner' && courseLink(course)" :href="courseLink(course)" target="_blank" rel="noopener noreferrer">{{ course.title }}</a>
              <strong v-else>{{ course.title ?? '课程 #' + course.course_id }}</strong>
              <small class="muted">
                {{ [course.subject_name, course.total_episodes === null ? null : course.total_episodes + ' 集',
                  course.duration_minutes === null ? null : course.duration_minutes + ' 分钟'].filter(Boolean).join(' · ') }}
              </small>
            </div>
            <span v-if="mode !== 'learner'" class="badge" :class="{ off: !course.available || course.status !== 'published' }">
              {{ !course.available ? '已删除或不可用' : course.status === 'published' ? '已上架' : '未上架' }}
            </span>
            <div v-if="editing" class="actions">
              <button :disabled="saving || index === 0" :aria-label="'上移 ' + (course.title ?? course.course_id)" @click="move(index, -1)">上移</button>
              <button :disabled="saving || index === courses.length - 1" :aria-label="'下移 ' + (course.title ?? course.course_id)" @click="move(index, 1)">下移</button>
              <button :disabled="saving" :aria-label="'从路线移除 ' + (course.title ?? course.course_id)" @click="courses.splice(index, 1)">移除</button>
            </div>
          </li>
        </ol>

        <section v-if="editing" class="catalogue">
          <h3>从 B 站课程库添加</h3>
          <form class="filters" @submit.prevent="search">
            <select v-model="scope" :disabled="optionsLoading || saving" aria-label="课程分组" @change="search">
              <option value="subject">本学科课程</option>
              <option value="other">其他学科课程（跨学科补充）</option>
            </select>
            <input v-model="keyword" maxlength="255" aria-label="搜索课程名称" placeholder="搜索课程名称">
            <button :disabled="optionsLoading || saving">查询</button>
          </form>
          <p v-if="optionsLoading" class="muted" role="status">正在加载可选课程…</p>
          <p v-else-if="optionsError" class="error" role="alert">{{ optionsError }} <button @click="loadOptions(1)">重试</button></p>
          <p v-else-if="!options.length" class="empty">当前分组没有匹配的可选课程。</p>
          <ul v-else class="course-list">
            <li v-for="course in options" :key="course.course_id">
              <div class="course-title">
                <strong>{{ course.title }}</strong>
                <small class="muted">{{ course.subject_name }} · {{ course.status === 'published' ? '已上架' : '未上架' }}</small>
              </div>
              <button :disabled="saving || selectedIds.has(course.course_id)" @click="add(course)">{{ selectedIds.has(course.course_id) ? '已添加' : '添加' }}</button>
            </li>
          </ul>
          <nav v-if="total > pageSize" class="actions pagination" aria-label="可选课程分页">
            <button :disabled="optionsLoading || saving || page <= 1" @click="loadOptions(page - 1)">上一页</button>
            <small class="muted">第 {{ page }} 页 · 共 {{ total }} 门</small>
            <button :disabled="optionsLoading || saving || page * pageSize >= total" @click="loadOptions(page + 1)">下一页</button>
          </nav>
        </section>
      </template>
    </section>
    <template #footer>
      <div class="actions drawer-footer">
        <button :disabled="saving" @click="beforeClose(() => { open = false })">关闭</button>
        <button v-if="editing && stamp" class="primary" :disabled="saving || loading || !dirty" @click="save">{{ saving ? '正在保存…' : '保存课程顺序' }}</button>
      </div>
    </template>
  </ElDrawer>
</template>

<style scoped>
.course-drawer, .drawer-footer { color: #263348; }
.section-heading, .course-list li, .actions, .filters { display: flex; align-items: center; gap: 10px; }
.section-heading { justify-content: space-between; }
h3 { font-size: 16px; margin: 12px 0; }
.muted { color: #657088; }
.description { white-space: pre-wrap; overflow-wrap: anywhere; }
.overview { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr)); gap: 12px; margin: 0 0 12px; }
.overview > div { padding: 12px 15px; border: 1px solid #eae7f5; border-radius: 8px; background: #faf9ff; }
.overview dt { color: #657088; font-size: 13px; }
.overview dd { margin: 6px 0 0; font-weight: 600; overflow-wrap: anywhere; }
.course-list { display: grid; gap: 7px; list-style: none; padding: 0; margin: 0; }
.course-list li { background: #f8f8fc; padding: 9px 12px; border-radius: 8px; flex-wrap: wrap; }
.course-title { display: grid; flex: 1 1 180px; min-width: 0; gap: 4px; font-size: 14px; overflow-wrap: anywhere; }
.course-title a { color: #5f49b3; }
.position { color: #5f49b3; font-weight: 700; min-width: 23px; text-align: center; }
.badge { border-radius: 5px; padding: 4px 6px; background: #edf8f0; color: #22744c; font-size: 12px; }
.badge.off { background: #edf0f4; color: #596677; }
.catalogue { margin-top: 24px; border-top: 1px solid #e9eaf2; padding-top: 8px; }
.filters { flex-wrap: wrap; margin-bottom: 12px; }
button, select, input { font: inherit; background: white; color: inherit; padding: 7px 9px; border: 1px solid #dfe3ec; border-radius: 6px; }
button { cursor: pointer; font-size: 13px; }
button:hover:not(:disabled) { border-color: #7c6fcd; }
button:disabled { opacity: .55; cursor: default; }
.primary { color: white; border-color: #7461c3; background: #7461c3; }
.pagination, .drawer-footer { justify-content: flex-end; }
.pagination { margin-top: 10px; }
.empty { padding: 14px; border-radius: 7px; color: #657088; background: #f8f8fc; }
.error { padding: 10px; border-radius: 7px; color: #a72540; background: #fff0f2; }
</style>
