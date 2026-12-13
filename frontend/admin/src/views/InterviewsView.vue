<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { ElConfigProvider, ElDialog, ElMessage, ElMessageBox, ElPagination } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/pagination/style/css'
import { useAdminAuth } from '../stores/auth'
import { difficulties, statuses, type Difficulty } from '../api/questions'
import { interviews, parseTags, type InterviewDetail, type InterviewOptions, type InterviewRow } from '../api/interviews'
import InterviewImportDialog from '../components/InterviewImportDialog.vue'

const auth = useAdminAuth()
const can = (key: string) => auth.session?.is_super || auth.session?.permissions.includes('kb:' + key)
const options = ref<InterviewOptions>({ subjects: [], topics: [] })
const rows = ref<InterviewRow[]>([])
const error = ref('')
const busy = ref(false)
const loading = ref(false)
const search = ref(false)
const page = ref(1)
const size = ref(20)
const total = ref(0)
const importing = ref(false)
const blankFilters = () => ({ subject_id: '' as number | '', keyword: '', difficulty: '', topic: '', status: '', unclassified: false })
const filters = reactive(blankFilters())
const editor = ref<'detail' | 'edit' | 'create'>('detail')
const opened = ref(false)
const selected = ref<InterviewDetail>()
const editorError = ref('')
const form = reactive({ subject_id: '' as number | '', topic: '', difficulty: 'medium' as Difficulty, prompt: '', answer: '', tags: '' })
const title = computed(() => ({ detail: '面试题详情', edit: '编辑主题与难度', create: '录入面试题' })[editor.value])
const message = (e: unknown) => e instanceof Error ? e.message : '操作失败，请重试'
let request = 0

async function load(target = 1) {
  const id = ++request
  error.value = ''
  loading.value = true
  const query = new URLSearchParams({ page: String(target), page_size: String(size.value), search: String(search.value) })
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, String(value).trim())
  try {
    const [opts, list] = await Promise.all([
      interviews.options(filters.subject_id),
      search.value && !filters.keyword.trim() ? Promise.resolve({ items: [], total: 0 }) : interviews.list(query),
    ])
    if (id !== request) return
    options.value = opts
    if (!list.items.length && list.total && target > 1) return load(1)
    page.value = target
    rows.value = list.items
    total.value = list.total
  } catch (e) {
    if (id === request) {
      error.value = message(e)
      rows.value = []
      total.value = 0
    }
  } finally {
    if (id === request) loading.value = false
  }
}

function reset(test = false) {
  search.value = test
  Object.assign(filters, blankFilters())
  load()
}

function create() {
  selected.value = undefined
  editor.value = 'create'
  editorError.value = ''
  Object.assign(form, { subject_id: filters.subject_id, topic: '', difficulty: 'medium', prompt: '', answer: '', tags: '' })
  opened.value = true
}

async function inspect(row: InterviewRow, edit = false) {
  busy.value = true
  try {
    const detail = await interviews.detail(row.id)
    selected.value = detail
    editor.value = edit ? 'edit' : 'detail'
    editorError.value = ''
    Object.assign(form, { topic: detail.topic ?? '', difficulty: detail.difficulty, prompt: detail.prompt, answer: detail.reference_answer ?? '' })
    opened.value = true
  } catch (e) { ElMessage.error(message(e)) }
  finally { busy.value = false }
}

async function save() {
  if (busy.value) return
  editorError.value = ''
  busy.value = true
  const labels = { topic: form.topic.trim() || null, difficulty: form.difficulty }
  try {
    if (selected.value) {
      await interviews.edit(selected.value.id, { ...labels, expected_updated_at: selected.value.updated_at })
    } else {
      if (!form.subject_id || !form.prompt.trim()) throw new Error('请选择方向并填写题干')
      await interviews.create({ ...labels, subject_id: form.subject_id, prompt: form.prompt.trim(),
        reference_answer: form.answer.trim() || null, tags: parseTags(form.tags) })
    }
    opened.value = false
    ElMessage.success(selected.value ? '已更新主题与难度' : '已保存为草稿')
    if (selected.value) await load(page.value)
    else reset()
  } catch (e) { editorError.value = message(e) }
  finally { busy.value = false }
}

async function change(row: InterviewRow, remove = false) {
  if (busy.value) return
  const live = row.status === 'published'
  const action = remove ? '删除' : live ? '下架' : '上架'
  const hint = remove ? (row.source_file ? '删除后如需重新导入，请保留原 PDF。' : '手工录入的题目没有源文档，删除后无法在此恢复。') :
    (live ? '下架后将从检索测试中移除。' : '上架后可通过检索测试查到该题。')
  try {
    await ElMessageBox.confirm(`确定${action}「${row.prompt.slice(0, 60)}」？${hint}`, '确认' + action,
      { confirmButtonText: action, cancelButtonText: '取消', type: remove ? 'warning' : 'info' })
  } catch { return }
  busy.value = true
  try {
    if (remove) await interviews.remove(row.id)
    else if (live) await interviews.unpublish(row.id)
    else await interviews.publish(row.id)
    ElMessage.success('已' + action)
    await load(page.value)
  } catch (e) { ElMessage.error(message(e)) }
  finally { busy.value = false }
}

onMounted(() => { if (can('view')) load() })
</script>

<template>
  <section v-if="can('view')" class="interviews">
    <header class="bar">
      <div class="intro">
        <h2>{{ search ? '检索测试' : '面试题库管理' }}</h2>
        <span>{{ search ? '仅匹配已上架题目的题干、主题和参考答案。' : '按学科维护面试题。题干和答案入库后只读，请在提交前核对。' }}</span>
      </div>
      <button v-if="can('search')" @click="reset(!search)">{{ search ? '返回题库' : '检索测试' }}</button>
      <template v-if="!search && can('upload')">
        <button @click="importing = true">导入 PDF</button>
        <button class="primary" @click="create">＋ 录入题目</button>
      </template>
    </header>
    <form class="bar filters" @submit.prevent="load()">
      <input v-model="filters.keyword" type="search" :placeholder="search ? '输入检索关键词' : '搜索题干'" aria-label="关键词" maxlength="255" :required="search">
      <select v-model="filters.subject_id" aria-label="方向" @change="filters.topic = ''; load()">
        <option value="">全部方向</option>
        <option v-for="s in options.subjects" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
      <select v-model="filters.topic" aria-label="主题" :disabled="filters.unclassified" @change="load()">
        <option value="">全部主题</option>
        <option v-for="t in options.topics" :key="t.name" :value="t.name">{{ t.name }}（{{ t.count }}）{{ t.configured ? '' : ' · 词表外' }}</option>
      </select>
      <select v-model="filters.difficulty" aria-label="难度" @change="load()">
        <option value="">全部难度</option>
        <option v-for="(d,k) in difficulties" :key="k" :value="k">{{ d }}</option>
      </select>
      <select v-if="!search" v-model="filters.status" aria-label="状态" @change="load()">
        <option value="">全部状态</option>
        <option v-for="(s,k) in statuses" :key="k" :value="k">{{ s }}</option>
      </select>
      <label><input v-model="filters.unclassified" type="checkbox" :disabled="!!filters.topic" @change="load()"> 只看未分类</label>
      <button class="primary" :disabled="loading">{{ search ? '检索' : '查询' }}</button>
      <button type="button" @click="reset(search)">重置</button>
    </form>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="table-wrap" :aria-busy="loading">
      <table>
        <thead><tr><th>题目</th><th>方向 / 来源</th><th>难度</th><th>主题</th><th>状态</th><th>操作</th></tr></thead>
        <tbody v-if="!loading">
          <tr v-for="row in rows" :key="row.id">
            <td><button class="link prompt" :disabled="busy" @click="inspect(row)">{{ row.prompt }}</button>
              <small v-if="row.tags">{{ row.tags.join(' · ') }}</small></td>
            <td>{{ row.subject_name }}<small>{{ row.source_file ? row.source_file + ' · 第 ' + row.source_page + ' 页 · 第 ' + row.source_seq + ' 题' : '手工录入' }}</small></td>
            <td data-label="难度">{{ difficulties[row.difficulty] }}</td><td data-label="主题">{{ row.topic || '未分类' }}</td>
            <td><span class="badge" :class="row.status">{{ statuses[row.status] }}</span></td>
            <td><div class="bar actions">
              <button class="link" :disabled="busy" @click="inspect(row)">详情</button>
              <template v-if="!search && can('edit')">
                <button class="link" :disabled="busy" @click="inspect(row,true)">编辑</button>
                <button class="link" :disabled="busy" @click="change(row)">{{ row.status === 'published' ? '下架' : '上架' }}</button>
              </template>
              <button v-if="!search && can('delete')" class="link danger" :disabled="busy" @click="change(row,true)">删除</button>
            </div></td>
          </tr>
        </tbody>
      </table>
      <p v-if="loading || !rows.length" class="empty" role="status">
        {{ loading ? '加载中…' : error ? '加载失败，请重试' : search && !filters.keyword.trim() ? '输入关键词，测试已上架题目的匹配结果' :
          filters.unclassified ? '没有符合条件的未分类题目' : '没有符合条件的面试题' }}
      </p>
    </div>
    <ElConfigProvider :locale="zhCn">
      <ElPagination :current-page="page" :page-size="size" :page-sizes="[10,20,50]" :total="total"
      layout="total, sizes, prev, pager, next" :pager-count="5" :disabled="loading"
      @size-change="size = $event; load()" @current-change="load" />
    </ElConfigProvider>
    <ElDialog v-model="opened" :title="title" width="min(720px,94vw)" :close-on-click-modal="false"
      :show-close="!busy" :close-on-press-escape="!busy">
      <form class="editor" @submit.prevent="save">
        <template v-if="selected">
          <div>{{ selected.subject_name }} · {{ statuses[selected.status] }} · {{ selected.source_file ? selected.source_file + ' 第 ' + selected.source_page + ' 页 · 第 ' + selected.source_seq + ' 题' : '手工录入' }}</div>
          <strong>{{ selected.prompt }}</strong>
          <div class="answer">{{ selected.reference_answer || '暂无参考答案' }}</div>
          <small>标签　{{ selected.tags?.join('、') || '无' }}</small>
        </template>
        <template v-else>
          <label>方向<select v-model="form.subject_id" required>
            <option value="" disabled>请选择学科</option>
            <option v-for="s in options.subjects" :key="s.id" :value="s.id">{{ s.name }}</option>
          </select></label>
          <label>题干<textarea v-model="form.prompt" rows="3" required maxlength="2000" /></label>
          <label>参考答案（选填）<textarea v-model="form.answer" rows="6" maxlength="15000" /></label>
          <label>标签<input v-model="form.tags" placeholder="多个标签用逗号分隔"></label>
        </template>
        <div v-if="editor === 'detail'">主题　{{ form.topic || '未分类' }}　 · 　难度　{{ difficulties[form.difficulty] }}</div>
        <div v-else class="bar">
          <label>主题<input v-model="form.topic" maxlength="128" list="interview-topics" placeholder="选择或输入，留空为未分类"></label>
          <datalist id="interview-topics"><option v-for="t in options.topics" :key="t.name" :value="t.name" /></datalist>
          <label>难度<select v-model="form.difficulty"><option v-for="(d,k) in difficulties" :key="k" :value="k">{{ d }}</option></select></label>
        </div>
        <p v-if="editorError" class="error" role="alert">{{ editorError }}</p>
        <footer class="bar">
          <button type="button" :disabled="busy" @click="opened = false">关闭</button>
          <button v-if="editor !== 'detail'" class="primary" :disabled="busy">{{ selected ? '保存修改' : '保存草稿' }}</button>
        </footer>
      </form>
    </ElDialog>
    <InterviewImportDialog v-if="importing" :options="options" :initial-subject="filters.subject_id"
      @close="importing = false" @imported="reset()" />
  </section>
  <p v-else>没有查看面试题库的权限。</p>
</template>

<style scoped src="../interviews.css">@media (max-width: 700px) {
  .filters { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filters input[type=search] { grid-column: 1 / -1; }
  .filters select { max-width: none; }
  table, tbody { display: block; min-width: 0; }
  thead { display: none; }
  tr { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; padding: 16px; border-bottom: 1px solid #eaedf3; }
  tr td, tr td:first-child, tr td:nth-child(2), tr td:nth-child(4) { width: auto; padding: 0; border: none; min-width: 0; }
  td:first-child, td:nth-child(2), td:last-child { flex-basis: 100%; }
  td[data-label]::before { content: attr(data-label) ' '; color: #657088; }
  .actions { gap: 22px; }
  .actions button { padding: 6px 0; }
}
</style>
<style scoped>
header { margin-bottom: 22px; }
h2 { margin: 0 0 8px; font-size: 24px; }
.intro { flex: 1 1 310px; }
.intro span, small, .empty { color: #657088; font-size: 14px; }
.filters { margin-bottom: 16px; }
.filters select { max-width: 195px; }
.table-wrap { border-radius: 12px; background: white; overflow: auto; border: 1px solid #e7eaf2; }
table { width: 100%; min-width: 840px; border-collapse: collapse; text-align: left; font-size: 14px; }
th, td { padding: 15px 13px; border-bottom: 1px solid #eaedf3; overflow-wrap: anywhere; }
th { background: #faf9fe; }
td:first-child { width: 34%; }
td:nth-child(2) { width: 22%; }
td:nth-child(4) { width: 12%; }
td small { display: block; font-size: 12px; line-height: 1.6; margin-top: 5px; }
.link { padding: 0; border: none; color: #6050ab; text-align: left; }
.link:hover { text-decoration: underline; }
.prompt { line-height: 1.6; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden; overflow-wrap: anywhere; }
.actions { flex-wrap: nowrap; white-space: nowrap; }
.danger { color: #ba3650; }
.empty { text-align: center; margin: 55px 0; }
.badge { border-radius: 5px; padding: 4px 7px; background: #f1eefb; color: #6552b1; white-space: nowrap; }
.published { background: #eaf7ee; color: #1f7547; }
.el-pagination { margin-top: 16px; flex-wrap: wrap; gap: 5px; justify-content: flex-end; }
.editor { display: grid; gap: 15px; overflow-wrap: anywhere; }
.answer { white-space: pre-wrap; line-height: 1.8; max-height: 40vh; overflow: auto; background: #f7f8fb; border-radius: 8px; padding: 14px; }
@media (max-width: 700px) {
  .filters { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filters input[type=search] { grid-column: 1 / -1; }
  .filters select { max-width: none; }
  table, tbody { display: block; min-width: 0; }
  thead { display: none; }
  tr { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; padding: 16px; border-bottom: 1px solid #eaedf3; }
  tr td, tr td:first-child, tr td:nth-child(2), tr td:nth-child(4) { width: auto; padding: 0; border: none; min-width: 0; }
  td:first-child, td:nth-child(2), td:last-child { flex-basis: 100%; }
  td[data-label]::before { content: attr(data-label) ' '; color: #657088; }
  .actions { gap: 22px; }
  .actions button { padding: 6px 0; }
}
</style>
