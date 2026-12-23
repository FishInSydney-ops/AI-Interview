<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElDialog, ElMessage, ElMessageBox } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import { routesApi, type RouteInfo, type RouteSummary, type SubjectOption } from '../api/routes'
import RouteCoursesDrawer from '../components/RouteCoursesDrawer.vue'
import { useAdminAuth } from '../stores/auth'

const auth = useAdminAuth()
const currentRoute = useRoute()
const router = useRouter()
const can = (action: string) => Boolean(auth.session?.is_super || auth.session?.permissions.includes('route:' + action))
const rows = ref<RouteSummary[]>([])
const subjects = ref<SubjectOption[]>([])
const keyword = ref('')
const subjectId = ref<number | ''>('')
const status = ref('')
const deleted = ref(false)
const page = ref(1)
const pageSize = 12
const total = ref(0)
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const formError = ref('')
const optionsError = ref('')
const formOpen = ref(false)
const editing = ref<RouteInfo | null>(null)
const emptyForm = { name: '', subject_id: 0, description: '', target_audience: '', education_requirement: '', is_enabled: false }
const form = ref({ ...emptyForm })
const selected = ref<
  { route: RouteInfo; mode: 'manage' | 'learner' }
  | { route: RouteSummary; mode: 'overview' }
  | null
>(null)
const failure = (reason: unknown) => reason instanceof Error ? reason.message : '操作失败，请重试'

async function loadSubjects() {
  optionsError.value = ''
  try {
    subjects.value = (await routesApi.subjects()).subjects
  } catch (reason) {
    optionsError.value = '学科选项加载失败：' + failure(reason)
  }
}

async function load(target = page.value) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const query = new URLSearchParams({
      deleted: String(deleted.value), keyword: keyword.value.trim(), page_size: String(pageSize),
    })
    if (subjectId.value) query.set('subject_id', String(subjectId.value))
    if (status.value) query.set('is_enabled', status.value)
    while (true) {
      query.set('page', String(target))
      const result = await routesApi.list(query)
      const lastPage = Math.max(1, Math.ceil(result.total / pageSize))
      if (target > lastPage) {
        target = lastPage
        continue
      }
      rows.value = result.items
      page.value = result.page
      total.value = result.total
      break
    }
  } catch (reason) {
    rows.value = []
    total.value = 0
    error.value = failure(reason)
  } finally {
    loading.value = false
  }
}

function toggleTrash() {
  deleted.value = !deleted.value
  subjectId.value = ''
  status.value = ''
  void load(1)
}

function openForm(route?: RouteSummary) {
  editing.value = route ?? null
  form.value = route
    ? {
      name: route.name, subject_id: route.subject_id, description: route.description ?? '',
      target_audience: route.target_audience ?? '', education_requirement: route.education_requirement ?? '',
      is_enabled: Boolean(route.is_enabled),
    }
    : { ...emptyForm, subject_id: subjects.value[0]?.id ?? 0 }
  formError.value = ''
  formOpen.value = true
}

async function saveForm() {
  const { name, subject_id, description, target_audience, education_requirement, is_enabled } = form.value
  if (saving.value) return
  if (!name.trim() || !subject_id) {
    formError.value = '请填写路线名称并选择归属学科'
    return
  }
  saving.value = true
  formError.value = ''
  try {
    const existing = editing.value
    const fields = {
      name: name.trim(), description: description.trim() || null, is_enabled,
      target_audience: target_audience.trim() || null,
      education_requirement: education_requirement.trim() || null,
    }
    const result = existing
      ? await routesApi.edit(existing.id, { ...fields, expected_updated_at: existing.updated_at })
      : await routesApi.create({ ...fields, subject_id })
    formOpen.value = false
    ElMessage.success(existing ? '路线资料已保存' : '路线已创建')
    if (!existing && can('edit')) selected.value = { route: result, mode: 'manage' }
    await load(existing ? page.value : 1)
  } catch (reason) {
    formError.value = failure(reason)
  } finally {
    saving.value = false
  }
}

async function changeRoute(route: RouteSummary, action: 'toggle' | 'remove' | 'restore') {
  if (saving.value || loading.value) return
  if (action === 'remove') {
    try {
      await ElMessageBox.confirm('删除后路线对学员不可见，课程库与路线的课程顺序不受影响。可在回收站恢复。', '删除学习路线', {
        type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消',
      })
    } catch {
      return
    }
  }
  saving.value = true
  error.value = ''
  try {
    if (action === 'toggle') {
      await routesApi.edit(route.id, { is_enabled: !route.is_enabled, expected_updated_at: route.updated_at })
    } else if (action === 'remove') {
      await routesApi.remove(route.id)
    } else {
      await routesApi.restore(route.id)
    }
    ElMessage.success(action === 'remove' ? '路线已移入回收站' : action === 'restore' ? '路线已恢复' : '路线状态已更新')
    await load()
  } catch (reason) {
    error.value = failure(reason)
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  if (!can('view')) return
  void load()
  await loadSubjects()
  if (currentRoute.query.action === 'create') {
    if (can('create') && !deleted.value && subjects.value.length > 0) {
      openForm()
    }
    void router.replace({ path: '/routes' })
  }
})
</script>

<template>
  <section class="routes-page">
    <header class="page-heading">
      <div>
        <h2>学习路线</h2>
        <p>从 B 站课程库编排学习顺序，管理各学科的路线发布。</p>
      </div>
      <template v-if="can('view')">
        <button :disabled="loading || saving" @click="toggleTrash">{{ deleted ? '返回路线列表' : '回收站' }}</button>
        <button v-if="can('create') && !deleted" class="primary" :disabled="saving || !subjects.length" @click="openForm()">＋ 新建路线</button>
      </template>
    </header>

    <p v-if="!can('view')" class="notice">当前账号没有查看学习路线的权限。</p>
    <template v-else>
      <p v-if="optionsError" class="error" role="alert">{{ optionsError }} <button @click="loadSubjects">重试</button></p>
      <p v-else-if="!subjects.length && !deleted && can('create') && !loading" class="notice">新建路线前，请先在学科管理中创建学科。</p>
      <form class="filters" @submit.prevent="load(1)">
        <input v-model="keyword" maxlength="128" placeholder="搜索路线名称" aria-label="路线名称">
        <select v-if="!deleted" v-model="subjectId" aria-label="筛选学科">
          <option value="">全部学科</option>
          <option v-for="subject in subjects" :key="subject.id" :value="subject.id">{{ subject.name }}</option>
        </select>
        <select v-model="status" aria-label="筛选路线状态">
          <option value="">全部状态</option>
          <option value="true">已启用</option>
          <option value="false">已禁用</option>
        </select>
        <button :disabled="loading || saving">查询</button>
      </form>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="loading" class="notice" role="status">正在加载路线…</p>
      <p v-else-if="!rows.length && !error" class="notice">{{ deleted ? '回收站暂无匹配路线。' : '暂无匹配路线，可调整筛选或新建路线。' }}</p>
      <div v-else-if="!loading" class="route-grid">
        <article v-for="route in rows" :key="route.id" class="route-card" :style="{ '--subject-color': route.theme_color }">
          <div class="card-title">
            <span class="icon" aria-hidden="true">{{ route.subject_icon || '🧭' }}</span>
            <div>
              <h3>{{ route.name }}</h3>
              <span class="muted">{{ route.subject_name }}{{ route.subject_deleted ? '（学科已删除）' : '' }}</span>
            </div>
            <span class="badge" :class="{ off: deleted || !route.is_enabled }">{{ deleted ? '已删除' : route.is_enabled ? '已启用' : '已禁用' }}</span>
          </div>
          <p class="description">{{ route.description || '暂无路线描述' }}</p>
          <div class="metrics">
            <span><b>{{ route.course_count }}</b> 门编排课程</span>
            <span><b>{{ route.published_count }}</b> 门已上架</span>
            <span><b>{{ route.duration_minutes ?? '—' }}</b> 分钟</span>
          </div>
          <footer v-if="!deleted">
            <button class="link" @click="selected = { route, mode: 'manage' }">{{ can('edit') ? '课程管理' : '查看课程' }}</button>
            <button class="link" @click="selected = { route, mode: 'overview' }">预览</button>
            <button class="link" @click="selected = { route, mode: 'learner' }">学员预览</button>
            <button v-if="can('edit')" :disabled="saving" @click="openForm(route)">编辑</button>
            <button v-if="can('edit')" :disabled="saving" @click="changeRoute(route, 'toggle')">{{ route.is_enabled ? '禁用' : '启用' }}</button>
            <button v-if="can('delete')" :disabled="saving" @click="changeRoute(route, 'remove')">删除</button>
          </footer>
          <footer v-else>
            <small class="muted">{{ route.deletion_batch_id ? '随学科删除 · 批次 ' + route.deletion_batch_id : '单独删除' }}</small>
            <button v-if="can('delete')" :disabled="saving || route.subject_deleted" @click="changeRoute(route, 'restore')">
              {{ route.subject_deleted ? '请先恢复学科' : '恢复路线' }}
            </button>
          </footer>
        </article>
      </div>
      <nav v-if="total > pageSize" class="pagination" aria-label="学习路线分页">
        <button :disabled="loading || page <= 1" @click="load(page - 1)">上一页</button>
        <span>第 {{ page }} 页 · 共 {{ total }} 条</span>
        <button :disabled="loading || page * pageSize >= total" @click="load(page + 1)">下一页</button>
      </nav>
    </template>

    <ElDialog v-model="formOpen" :title="editing ? '编辑路线资料' : '新建学习路线'" width="min(540px, 94vw)"
      :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving">
      <form class="route-form" @submit.prevent="saveForm">
        <p v-if="formError" class="error" role="alert">{{ formError }}</p>
        <label>路线名称<input v-model="form.name" required maxlength="128" placeholder="例如：Python 基础入门"></label>
        <label v-if="!editing">归属学科<select v-model="form.subject_id" required>
          <option v-for="subject in subjects" :key="subject.id" :value="subject.id">{{ subject.name }}</option>
        </select></label>
        <label>适用人群<input v-model="form.target_audience" maxlength="255" placeholder="选填，例如：AI 初学者"></label>
        <label>学历要求<input v-model="form.education_requirement" maxlength="255" placeholder="选填，例如：本科及以上；无要求请填写「不限」"></label>
        <label>路线描述<textarea v-model="form.description" rows="4" maxlength="1000"></textarea></label>
        <label class="checkbox"><input v-model="form.is_enabled" type="checkbox">启用路线</label>
        <p v-if="!editing" class="muted">创建后可在「课程管理」中选择课程、编排顺序，再启用路线。</p>
        <footer>
          <button type="button" :disabled="saving" @click="formOpen = false">取消</button>
          <button class="primary" :disabled="saving">{{ saving ? '保存中…' : '保存路线' }}</button>
        </footer>
      </form>
    </ElDialog>
    <RouteCoursesDrawer v-if="selected" :route="selected.route" :mode="selected.mode" :editable="can('edit')"
      :subject-name="selected.mode === 'overview' ? selected.route.subject_name : undefined"
      @close="selected = null" @saved="load()" />
  </section>
</template>

<style scoped>
.routes-page { color: #263348; }
.page-heading, .card-title, .filters, footer, .metrics, .pagination { display: flex; align-items: center; gap: 10px; }
.page-heading { margin-bottom: 22px; flex-wrap: wrap; }
.page-heading > div, .card-title > div { flex: 1; min-width: 0; }
h2 { margin: 0 0 8px; font-size: 24px; }
h3 { margin: 0 0 5px; font-size: 17px; overflow-wrap: anywhere; }
.muted, .page-heading p, .description, .metrics, .pagination { color: #657088; font-size: 13px; }
.page-heading p { margin: 0; }
.filters { flex-wrap: wrap; margin-bottom: 20px; }
input, select, textarea, button { font: inherit; padding: 8px 11px; border: 1px solid #dfe3ec; border-radius: 7px; background: white; color: inherit; }
button { cursor: pointer; }
button:hover:not(:disabled) { border-color: #7c6fcd; }
button:disabled { opacity: .55; cursor: default; }
.primary { color: white; border-color: #7461c3; background: #7461c3; }
.link { color: #6754ba; background: #f7f5ff; border-color: #e9e2ff; }
.route-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 18px; }
.route-card { display: flex; flex-direction: column; min-width: 0; background: #fff; border: 1px solid #e7eaf2; border-top: 3px solid var(--subject-color); border-radius: 12px; padding: 18px; }
.icon { padding: 9px; border-radius: 9px; background: color-mix(in srgb, var(--subject-color) 12%, white); }
.badge { color: #22744c; background: #edf8f0; border-radius: 6px; padding: 4px 7px; font-size: 12px; white-space: nowrap; }
.badge.off { color: #596677; background: #edf0f4; }
.description { min-height: 40px; line-height: 20px; overflow-wrap: anywhere; overflow: hidden; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.metrics { margin-top: auto; flex-wrap: wrap; gap: 10px 16px; padding: 8px 0 14px; border-bottom: 1px solid #eef0f5; }
.metrics b { color: #4c3ba6; }
footer { flex-wrap: wrap; margin-top: 12px; }
footer button { font-size: 13px; padding: 6px 9px; }
.pagination { justify-content: flex-end; margin-top: 18px; }
.route-form, .route-form label { display: grid; gap: 8px; }
.route-form { gap: 16px; }
.route-form .checkbox { display: flex; align-items: center; }
.route-form footer { justify-content: flex-end; }
.error, .notice { padding: 12px; border-radius: 8px; }
.error { background: #fff0f2; color: #a72540; }
.notice { background: #f5f4fb; color: #5c5379; }
@media (max-width: 580px) { .page-heading > div { flex-basis: 100%; } .filters input { flex: 1 1 100%; min-width: 0; } }
</style>
