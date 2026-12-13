<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElConfigProvider, ElDialog, ElMessage, ElMessageBox, ElPagination } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/pagination/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/message/style/css'
import { useAdminAuth } from '../stores/auth'
import { students, type Student, type StudentAction, type StudentDetail, type StudentFilter } from '../api/students'

const auth = useAdminAuth()
const can = (key: string) => auth.session?.is_super || auth.session?.permissions.includes('student:' + key)
const writable = computed(() => can('edit') || can('delete'))
const actions = { enable: '启用', disable: '禁用', delete: '删除' }
const keyword = ref('')
const status = ref<StudentFilter['enabled']>(null)
const applied = ref<StudentFilter>({ keyword: '', enabled: null })
const rows = ref<Student[]>([])
const selected = ref<number[]>([])
const checked = computed(() => rows.value.filter(r => selected.value.includes(r.id)))
const all = computed(() => rows.value.length > 0 && checked.value.length === rows.value.length)
const page = ref(1)
const size = ref(20)
const total = ref(0)
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const detail = ref<StudentDetail>()
const dialog = ref(false)
const password = ref('')
const timeFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric',
  month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
const when = (date: string | null) => date ? timeFormat.format(new Date(date)) : '暂无记录'
const nameOf = (s: Student) => s.nickname?.trim() || s.username
const initial = (s: Student) => Array.from(nameOf(s))[0]?.toUpperCase()
const reason = (e: unknown) => e instanceof Error ? e.message : '操作失败，请稍后重试'
let sequence = 0

async function load(target = 1): Promise<void> {
  const request = ++sequence
  selected.value = []
  loading.value = true
  error.value = ''
  try {
    const data = await students.list(applied.value, target, size.value)
    if (request !== sequence) return
    const last = Math.max(1, Math.ceil(data.total / size.value))
    if (target > last) return load(last)
    rows.value = data.items
    total.value = data.total
    page.value = target
  } catch (e) {
    if (request === sequence) {
      rows.value = []
      total.value = 0
      error.value = reason(e)
    }
  } finally {
    if (request === sequence) loading.value = false
  }
}

function query(reset = false) {
  if (reset) { keyword.value = ''; status.value = null }
  applied.value = { keyword: keyword.value.trim(), enabled: status.value }
  load()
}

async function inspect(id: number) {
  busy.value = true
  try {
    detail.value = await students.detail(id)
    dialog.value = true
  } catch (e) { ElMessage.error(reason(e)) }
  finally { busy.value = false }
}

async function change(action: StudentAction, targets: Student[]) {
  if (busy.value || !targets.length) return
  const verb = actions[action]
  const names = targets.slice(0, 4).map(s => s.username).join('、')
  const who = targets.length > 4 ? names + ' 等 ' + targets.length + ' 名学员' : names
  const hint = action === 'delete' ? '将撤销会话和临时密码，保留学习记录。删除后无法在此恢复。' :
    action === 'disable' ? '将撤销现有登录会话和未使用的临时密码。' : '启用后，之前撤销的会话不会恢复。'
  try {
    await ElMessageBox.confirm(`确认${verb}「${who}」？${hint}`, '确认' + verb,
      { type: 'warning', confirmButtonText: '确认' + verb, cancelButtonText: '取消' })
  } catch { return }
  busy.value = true
  try {
    const result = await students.change(action, targets.map(s => s.id))
    ElMessage.success(`已${verb} ${result.changed_count} 名学员`)
    await load(page.value)
  } catch (e) { ElMessage.error(reason(e)); await load(page.value) }
  finally { busy.value = false }
}

async function issue(student: Student) {
  try {
    await ElMessageBox.confirm(`为「${student.username}」生成临时密码？之前的临时密码和改密会话将失效，原密码保持有效。学员端登录尚未开放。`,
      '生成临时密码', { confirmButtonText: '确认生成', cancelButtonText: '取消', type: 'warning' })
  } catch { return }
  busy.value = true
  try { password.value = (await students.issue(student.id)).temporary_password }
  catch (e) { ElMessage.error(reason(e)) }
  finally { busy.value = false }
}

async function download() {
  busy.value = true
  try { await students.exportCsv(applied.value) }
  catch (e) { ElMessage.error(reason(e)) }
  finally { busy.value = false }
}
onMounted(() => { if (can('view')) load() })
</script>

<template>
  <section v-if="can('view')" class="students">
    <header>
      <div><h2>学员管理</h2><p>查看前台注册学员的账号状态和学习记录。</p></div>
      <button v-if="can('export')" class="primary" :disabled="busy || loading || !total" @click="download">导出筛选结果 CSV</button>
    </header>
    <div class="panel">
      <div class="toolbar">
        <form @submit.prevent="query()">
          <input v-model="keyword" type="search" aria-label="搜索学员" placeholder="搜索用户名、昵称或手机号" maxlength="128" :disabled="busy">
          <select v-model="status" aria-label="账号状态" :disabled="busy" @change="query()">
            <option :value="null">全部状态</option><option :value="1">已启用</option><option :value="0">已禁用</option>
          </select>
          <button class="primary" :disabled="busy || loading">查询</button>
          <button type="button" :disabled="busy" @click="query(true)">重置</button>
        </form>
        <div v-if="writable" class="batch">
          <template v-if="can('edit')">
            <button :disabled="busy || !checked.some(s => !s.enabled)" @click="change('enable', checked)">批量启用</button>
            <button :disabled="busy || !checked.some(s => s.enabled)" @click="change('disable', checked)">批量禁用</button>
          </template>
          <button v-if="can('delete')" class="danger" :disabled="busy || !checked.length" @click="change('delete', checked)">批量删除</button>
        </div>
      </div>
      <label v-if="writable && rows.length && !loading" class="mobile-all">
        <input type="checkbox" :checked="all" :indeterminate="!!selected.length && !all" :disabled="busy"
          @change="selected = all ? [] : rows.map(s => s.id)"> 全选本页
      </label>
      <div v-if="selected.length" class="selection">
        已选中本页 {{ selected.length }} 名学员
        <button class="link" :disabled="busy" @click="selected = []">取消选择</button>
      </div>
      <div v-if="error" class="empty error" role="alert">{{ error }} <button @click="load()">重试</button></div>
      <div v-else class="scroll">
        <table>
          <thead><tr>
            <th v-if="writable"><input type="checkbox" aria-label="全选本页" :checked="all" :indeterminate="!!selected.length && !all"
              :disabled="loading || busy || !rows.length" @change="selected = all ? [] : rows.map(s => s.id)"></th>
            <th>学员</th><th>手机号</th><th>注册时间</th><th>学习天数</th><th>刷题 / 面试</th><th>状态</th><th>操作</th>
          </tr></thead>
          <tbody v-if="!loading">
            <tr v-for="s in rows" :key="s.id" :class="{ selected: selected.includes(s.id) }">
              <td v-if="writable" class="check"><input v-model="selected" :value="s.id" type="checkbox" :disabled="busy" :aria-label="'选择 ' + s.username"></td>
              <td class="identity"><button class="person" :disabled="busy" @click="inspect(s.id)">
                <span class="avatar">{{ initial(s) }}</span>
                <span>{{ nameOf(s) }}<small v-if="s.nickname">{{ s.username }}</small></span>
              </button></td>
              <td data-label="手机号">{{ s.phone || '—' }}</td>
              <td data-label="注册时间">{{ when(s.created_at) }}</td>
              <td data-label="学习天数">{{ s.statistics.learning_days }} 天</td>
              <td data-label="刷题 / 面试">{{ s.statistics.answered_count }} / {{ s.statistics.interview_count ?? '—' }}</td>
              <td><span class="badge" :class="{ off: !s.enabled }">{{ s.enabled ? '已启用' : '已禁用' }}</span></td>
              <td class="actions"><div>
                <button class="link" :disabled="busy" @click="inspect(s.id)">详情</button>
                <button v-if="can('edit')" class="link" :disabled="busy" @click="change(s.enabled ? 'disable' : 'enable', [s])">{{ s.enabled ? '禁用' : '启用' }}</button>
                <button v-if="can('delete')" class="link danger" :disabled="busy" @click="change('delete', [s])">删除</button>
              </div></td>
            </tr>
          </tbody>
        </table>
        <div v-if="loading" class="empty" role="status">正在加载学员…</div>
        <div v-else-if="!rows.length" class="empty">
          <strong>没有找到匹配的学员</strong>
          <button v-if="applied.keyword || applied.enabled !== null" class="link" @click="query(true)">清除筛选</button>
          <p v-else>前台注册的学员会显示在这里，后台无需手动新增。</p>
        </div>
      </div>
      <ElConfigProvider :locale="zhCn">
        <ElPagination :current-page="page" :page-size="size" :page-sizes="[10, 20, 50, 100]" :total="total"
          layout="total, sizes, prev, pager, next" :pager-count="5" :disabled="busy || loading"
          @current-change="load" @size-change="size = $event; load()" />
      </ElConfigProvider>
    </div>
    <ElDialog v-model="dialog" title="学员详情" width="min(760px,94vw)" :close-on-click-modal="false"
      :close-on-press-escape="!busy" :show-close="!busy" @closed="password = ''; detail = undefined">
      <div v-if="detail" class="profile">
        <aside>
          <span class="avatar">{{ initial(detail) }}</span>
          <h3>{{ nameOf(detail) }}</h3>
          <span class="badge" :class="{ off: !detail.enabled }">{{ detail.enabled ? '已启用' : '已禁用' }}</span>
          <dl>
            <dt>用户名</dt><dd>{{ detail.username }}</dd>
            <dt>手机号</dt><dd>{{ detail.phone || '—' }}</dd>
            <dt>邮箱</dt><dd>{{ detail.email || '—' }}</dd>
            <dt>注册时间</dt><dd>{{ when(detail.created_at) }}</dd>
            <dt>最后登录</dt><dd>{{ when(detail.last_login_at) }}</dd>
          </dl>
        </aside>
        <div>
          <h3>学习统计</h3>
          <div class="stats">
            <div><strong>{{ detail.statistics.learning_days }}</strong>学习天数</div>
            <div><strong>{{ detail.statistics.completed_courses }}</strong>已学课程</div>
            <div><strong>{{ detail.statistics.answered_count }}</strong>刷题总数</div>
            <div><strong>{{ detail.statistics.accuracy === null ? '—' : (detail.statistics.accuracy * 100).toFixed(1) + '%' }}</strong>正确率</div>
          </div>
          <p>按上海时间统计完成练习的天数。正确率包含未完成练习中已判定的作答。</p>
          <h3>面试记录</h3><p>{{ detail.statistics.interview_count === null ? 'AI 面试尚未接入，暂无统计数据。' : '累计面试 ' + detail.statistics.interview_count + ' 次' }}</p>
        </div>
      </div>
      <div v-if="password" class="credential" role="status">临时密码仅本次显示，关闭后无法再次查看。<code>{{ password }}</code></div>
      <template #footer>
        <button v-if="detail?.enabled && can('reset') && !password" :disabled="busy" @click="issue(detail)">生成临时密码</button>
        <button class="primary" :disabled="busy" @click="dialog = false">关闭</button>
      </template>
    </ElDialog>
  </section>
  <p v-else>没有查看学员的权限。</p>
</template>

<style scoped>
.students { color: #253148; }
header, .toolbar, form, .batch, .selection, .actions div, .person { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
header, .toolbar { justify-content: space-between; }
header { margin-bottom: 20px; }
h2 { margin: 0 0 6px; font-size: 24px; }
p, small, dt { color: #68758d; line-height: 1.65; }
p { margin: 0; }
button, input, select { font: inherit; color: inherit; border: 1px solid #dfe3ec; border-radius: 7px; padding: 9px 12px; background: white; min-width: 0; }
button { cursor: pointer; }
button:hover:not(:disabled) { border-color: #7461c3; }
:disabled { opacity: .5; cursor: default; }
input[type=checkbox] { margin: 0; accent-color: #7461c3; width: 15px; height: 15px; }
input[type=search] { width: 245px; max-width: 100%; }
.primary { background: #705bbd; border-color: #705bbd; color: #fff; }
.link, .person { background: transparent; border: 0; color: #6049aa; padding: 4px 0; }
.link:hover:not(:disabled) { text-decoration: underline; }
.danger { color: #b52e48; border-color: #edc8d0; }
.panel { background: white; border: 1px solid #e6e9f0; border-radius: 12px; overflow: hidden; }
.toolbar, .selection { padding: 18px; }
.selection { padding-block: 7px; background: #f3f0ff; color: #5742a7; gap: 18px; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; text-align: left; }
th, td { border-bottom: 1px solid #eaedf3; padding: 14px 12px; white-space: nowrap; }
th { background: #faf9fe; color: #566279; font-weight: 600; }
th:first-child, td:first-child { padding-left: 18px; }
.person { text-align: left; flex-wrap: nowrap; color: #27344c; max-width: 220px; white-space: normal; overflow-wrap: anywhere; }
.person:hover { color: #6049aa; }
.avatar { display: inline-grid; place-items: center; width: 36px; height: 36px; flex-shrink: 0; color: #6955ad; background: #eeeafd; border-radius: 50%; font-weight: 600; }
small { display: block; margin-top: 2px; }
.badge { display: inline-block; border-radius: 5px; color: #21724b; padding: 4px 8px; background: #e9f7ee; font-size: 13px; }
.off { color: #99452e; background: #fff0ea; }
.empty { display: grid; justify-items: center; align-content: center; min-height: 235px; gap: 9px; padding: 16px; color: #657088; }
.empty strong { color: #344158; font-size: 16px; }
.error { color: #aa2541; }
.el-pagination { justify-content: flex-end; flex-wrap: wrap; gap: 6px; padding: 15px 18px; }
.profile { display: grid; grid-template-columns: 40% 1fr; gap: 24px; overflow-wrap: anywhere; }
aside { background: #f7f8fb; border-radius: 10px; padding: 18px; text-align: center; }
aside .avatar { width: 54px; height: 54px; font-size: 22px; }
h3 { margin: 12px 0; color: #2e3750; font-size: 16px; }
dl { display: grid; grid-template-columns: auto 1fr; text-align: left; gap: 10px; margin: 22px 0 0; line-height: 1.65; }
dd { margin: 0; text-align: right; }
.stats { display: grid; grid-template-columns: repeat(2,1fr); gap: 10px; margin-bottom: 14px; }
.stats div { display: grid; gap: 5px; background: #f6f4fc; border-radius: 8px; padding: 14px; color: #68758d; }
.stats strong { color: #624cad; font-size: 23px; }
.profile p { font-size: 13px; }
.credential { padding: 12px; margin-top: 12px; background: #fffaec; border-radius: 8px; }
code { display: block; padding-top: 8px; user-select: all; overflow-wrap: anywhere; }
button + .primary { margin-left: 8px; }
.mobile-all { display: none; }
@media (max-width: 850px) {
  .mobile-all { display: flex; gap: 8px; align-items: center; padding: 0 16px 12px; }
  .profile { grid-template-columns: 1fr; gap: 10px; }
  .toolbar { padding: 14px; }
  .batch { gap: 8px; }
  .batch button { padding: 8px; }
  input[type=search] { width: 100%; }
  table, tbody { display: block; }
  thead { display: none; }
  tr { display: flex; align-items: center; gap: 11px; flex-wrap: wrap; border-top: 1px solid #eaedf3; padding: 12px 16px; }
  td, td:first-child { padding: 0; border: 0; font-size: 13px; }
  .identity { flex: 1; }
  .person { max-width: 100%; }
  td[data-label] { flex-basis: 100%; }
  td[data-label]::before { content: attr(data-label) '　'; color: #68758d; }
  .actions { margin-left: auto; }
}
</style>
