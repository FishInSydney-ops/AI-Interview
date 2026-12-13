<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElDialog, ElMessage, ElMessageBox } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import { difficulties, kinds, questionsApi, statuses, type Difficulty, type Kind, type QuestionOption,
  type QuestionRow, type StageOption, type Status } from '../api/questions'
import QuestionImportDialog from '../components/QuestionImportDialog.vue'
import { useAdminAuth } from '../stores/auth'

const auth = useAdminAuth()
const can = (action: string) => Boolean(auth.session?.is_super || auth.session?.permissions.includes('question:' + action))
const rows = ref<QuestionRow[]>([])
const stages = ref<StageOption[]>([])
const filters = ref({ keyword: '', subject_id: 0, stage_id: 0, question_type: '', difficulty: '', status: '' })
const activeFilters = ref({ ...filters.value })
const deleted = ref(false)
const importOpen = ref(false)
const page = ref(1)
const pageSize = 20
const total = ref(0)
const totalPages = computed(() => Math.ceil(total.value / pageSize))
const numberedPages = computed(() => {
  const pages = Array.from({ length: Math.min(5, totalPages.value) }, (_, index) => index + 1)
  return totalPages.value > 5 ? [...pages, totalPages.value] : pages
})
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const editorOpen = ref(false)
const editorLoading = ref(false)
const editorError = ref('')
const readOnly = ref(false)
const rowSelected = ref<QuestionRow | null>(null)
const subjects = computed(() => [...new Map(stages.value.map(stage => [stage.subject_id, stage.subject_name]))])
const filterStages = computed(() => stages.value.filter(stage => !filters.value.subject_id || stage.subject_id === filters.value.subject_id))
const emptyOptions = (kind: Kind): QuestionOption[] => {
  const count = kind === 'short_answer' ? 0 : kind === 'judgment' ? 2 : 4
  return Array.from({ length: count }, (_, index) => ({
    option_order: index + 1, content: '', is_correct: false,
  }))
}
const emptyForm = () => ({
  stage_id: stages.value[0]?.id ?? 0, question_type: 'single' as Kind, difficulty: 'easy' as Difficulty,
  prompt: '', explanation: '', tagsText: '', reference_source: '', reference_answer: '', options: emptyOptions('single'),
  updated_at: '', status: 'draft' as Status,
})
const form = ref(emptyForm())
const isShort = computed(() => form.value.question_type === 'short_answer')
const wrong = (reason: unknown) => reason instanceof Error ? reason.message : '操作失败，请重试'
const letter = (order: number) => String.fromCharCode(64 + order)

async function load(target = page.value) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const query = new URLSearchParams({ deleted: String(deleted.value), page_size: String(pageSize) })
    for (const [field, value] of Object.entries(activeFilters.value)) if (value) query.set(field, String(value))
    query.set('page', String(target))
    let result = await questionsApi.list(query)
    if (!result.items.length && target > 1) {
      target = Math.max(1, Math.ceil(result.total / pageSize))
      query.set('page', String(target))
      result = await questionsApi.list(query)
    }
    rows.value = result.items
    total.value = result.total
    page.value = target
  } catch (reason) {
    error.value = wrong(reason)
    rows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function loadStages() {
  try {
    stages.value = (await questionsApi.stages()).stages
  } catch (reason) {
    error.value = '学科阶段加载失败：' + wrong(reason)
  }
}

function search() {
  if (loading.value) return
  activeFilters.value = { ...filters.value, keyword: filters.value.keyword.trim() }
  void load(1)
}

function filterByType() {
  activeFilters.value = { ...activeFilters.value, question_type: filters.value.question_type }
  void load(1)
}

async function showEditor(row: QuestionRow | null, viewing = false) {
  rowSelected.value = row
  readOnly.value = viewing
  form.value = emptyForm()
  editorError.value = ''
  editorOpen.value = true
  if (!row) return
  editorLoading.value = true
  try {
    const detail = await questionsApi.detail(row.id)
    form.value = {
      ...detail, explanation: detail.explanation ?? '', reference_answer: detail.reference_answer ?? '',
      reference_source: detail.reference_source ?? '', tagsText: detail.tags?.join('，') ?? '',
    }
  } catch (reason) {
    editorError.value = wrong(reason)
  } finally {
    editorLoading.value = false
  }
}

function selectAnswer(option: QuestionOption, event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  if (form.value.question_type !== 'multiple') {
    form.value.options.forEach(choice => { choice.is_correct = false })
  }
  option.is_correct = checked
}

function addOption() {
  const order = [1, 2, 3, 4, 5, 6].find(number => !form.value.options.some(option => option.option_order === number))
  if (!order) return
  form.value.options.push({ option_order: order, content: '', is_correct: false })
  form.value.options.sort((left, right) => left.option_order - right.option_order)
}

async function save() {
  if (busy.value || editorLoading.value || readOnly.value) return
  const draft = form.value
  busy.value = true
  editorError.value = ''
  try {
    const fields = {
      prompt: draft.prompt.trim(), explanation: draft.explanation.trim() || null, difficulty: draft.difficulty,
      reference_source: draft.reference_source.trim() || null, reference_answer: isShort.value ? draft.reference_answer.trim() : null,
      tags: draft.tagsText.split(/[,，、;；\n]+/).map(tag => tag.trim()).filter(Boolean),
      options: isShort.value ? [] : draft.options.map(option => ({ ...option, content: option.content.trim() })),
    }
    if (rowSelected.value) {
      await questionsApi.edit(rowSelected.value.id, { ...fields, expected_updated_at: draft.updated_at })
    } else {
      await questionsApi.create({ ...fields, stage_id: draft.stage_id, question_type: draft.question_type })
    }
    editorOpen.value = false
    ElMessage.success('题目已保存')
    await load(rowSelected.value ? page.value : 1)
  } catch (reason) {
    editorError.value = wrong(reason)
  } finally {
    busy.value = false
  }
}

const actions = {
  publish: { title: '核验并上架', message: '确认已人工检查题干、选项和正确答案？', run: questionsApi.publish },
  unpublish: { title: '下架', message: '下架后题目不再供学员作答，历史记录保留。', run: questionsApi.unpublish },
  remove: { title: '移入回收站', message: '删除不影响历史作答，可在回收站恢复。', run: questionsApi.remove },
  restore: { title: '恢复', message: '恢复题目及其原有状态。', run: questionsApi.restore },
} as const

async function change(row: QuestionRow, action: keyof typeof actions) {
  const task = actions[action]
  try {
    await ElMessageBox.confirm(task.message, task.title, {
      confirmButtonText: task.title, cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }
  busy.value = true
  error.value = ''
  try {
    await task.run(row.id)
    ElMessage.success('操作成功')
    await load()
  } catch (reason) {
    error.value = wrong(reason)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  if (!can('view')) return
  void load()
  void loadStages()
})
</script>

<template>
  <section class="question-page">
    <header>
      <div><h2>题库管理</h2><p>按学科和阶段维护题目。简答题仅供管理端使用。</p></div>
      <template v-if="can('view')">
        <button :disabled="loading || busy" @click="deleted = !deleted; load(1)">{{ deleted ? '返回题目列表' : '回收站' }}</button>
        <button v-if="!deleted && can('import')" @click="importOpen = true">导入 Excel</button>
        <button v-if="!deleted && can('create')" class="primary" :disabled="!stages.length" @click="showEditor(null)">＋ 新建题目</button>
      </template>
    </header>
    <p v-if="!can('view')">当前账号没有查看题库的权限。</p>
    <template v-else>
      <form class="toolbar" @submit.prevent="search">
        <input v-model="filters.keyword" maxlength="255" aria-label="题干关键词" placeholder="搜索题干">
        <select v-model="filters.subject_id" aria-label="学科" @change="filters.stage_id = 0">
          <option :value="0">全部学科</option>
          <option v-for="[id, name] in subjects" :key="id" :value="id">{{ name }}</option>
        </select>
        <select v-model="filters.stage_id" aria-label="阶段">
          <option :value="0">全部阶段</option>
          <option v-for="stage in filterStages" :key="stage.id" :value="stage.id">{{ stage.name }}</option>
        </select>
        <select v-model="filters.question_type" aria-label="题型" :disabled="loading || busy" @change="filterByType">
          <option value="">全部题型</option><option v-for="(name, key) in kinds" :key="key" :value="key">{{ name }}</option>
        </select>
        <select v-model="filters.difficulty" aria-label="难度">
          <option value="">全部难度</option><option v-for="(name, key) in difficulties" :key="key" :value="key">{{ name }}</option>
        </select>
        <select v-model="filters.status" aria-label="状态">
          <option value="">全部状态</option><option v-for="(name, key) in statuses" :key="key" :value="key">{{ name }}</option>
        </select>
        <button :disabled="loading || busy">查询</button>
      </form>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="loading" class="notice" role="status">正在加载题目…</p>
      <div v-else-if="rows.length" class="table-wrap">
        <table>
          <thead><tr><th>题干</th><th>学科 / 阶段</th><th>题型</th><th>难度</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="row in rows" :key="row.id">
              <td><button class="prompt" @click="showEditor(row, true)">{{ row.prompt }}</button>
                <small v-if="row.tags?.length" class="tags">{{ row.tags.join(' · ') }}</small>
              </td>
              <td>{{ row.subject_name }}<small>{{ row.stage_name }}</small></td>
              <td>{{ kinds[row.question_type] }}</td><td>{{ difficulties[row.difficulty] }}</td>
              <td><span class="badge" :class="{ published: row.status === 'published' && !deleted }">
                {{ deleted ? '已删除' : row.question_type === 'short_answer' ? '仅后台' : statuses[row.status] }}
              </span></td>
              <td><div class="actions">
                <template v-if="!deleted">
                  <button v-if="can('edit')" :disabled="busy" @click="showEditor(row)">编辑</button>
                  <button v-if="can('review') && row.question_type !== 'short_answer'" :disabled="busy"
                    @click="change(row, row.status === 'published' ? 'unpublish' : 'publish')">{{ row.status === 'published' ? '下架' : '上架' }}</button>
                  <button v-if="can('delete')" :disabled="busy" @click="change(row, 'remove')">删除</button>
                </template>
                <button v-else-if="can('delete')" :disabled="busy" @click="change(row, 'restore')">恢复</button>
              </div></td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!error" class="notice">{{ deleted ? '回收站暂无符合筛选条件的题目。' : '暂无符合筛选条件的题目。' }}</p>
      <nav v-if="!error && (!loading || total)" class="pagination" aria-label="题目分页">
        <span>共 {{ total }} 题 · 共 {{ totalPages }} 页 · 第 {{ totalPages ? page : 0 }} 页</span>
        <button :disabled="loading || busy || page <= 1" @click="load(page - 1)">上一页</button>
        <template v-for="target in numberedPages" :key="target">
          <span v-if="totalPages > 6 && target === totalPages" aria-label="中间页码已省略">…</span>
          <button :aria-label="'第 ' + target + ' 页'" :aria-current="target === page ? 'page' : undefined"
            :disabled="loading || busy" @click="target !== page && load(target)">{{ target }}</button>
        </template>
        <button :disabled="loading || busy || page >= totalPages" @click="load(page + 1)">下一页</button>
      </nav>
    </template>
    <ElDialog v-model="editorOpen" :title="readOnly ? '题目详情' : rowSelected ? '编辑题目' : '新建题目'" width="min(820px, 94vw)"
      :close-on-click-modal="false" :show-close="!busy && !editorLoading" :close-on-press-escape="!busy && !editorLoading">
      <p v-if="editorError" class="error" role="alert">{{ editorError }}</p>
      <p v-if="editorLoading" role="status">正在加载题目…</p>
      <form v-else-if="!rowSelected || form.updated_at" class="editor" @submit.prevent="save">
        <div class="form-meta">
          <label v-if="!rowSelected">所属阶段<select v-model="form.stage_id" required>
            <option v-for="stage in stages" :key="stage.id" :value="stage.id">{{ stage.subject_name }} / {{ stage.name }}</option>
          </select></label>
          <label v-else>所属阶段<span>{{ rowSelected.subject_name }} / {{ rowSelected.stage_name }}</span></label>
          <label>题型<select v-model="form.question_type" :disabled="!!rowSelected" @change="form.options = emptyOptions(form.question_type)">
            <option v-for="(name, key) in kinds" :key="key" :value="key">{{ name }}</option>
          </select></label>
          <label>难度<select v-model="form.difficulty" :disabled="readOnly">
            <option v-for="(name, key) in difficulties" :key="key" :value="key">{{ name }}</option>
          </select></label>
        </div>
        <p v-if="!readOnly && form.status === 'published'">已上架题目的题干、选项和答案须下架后修改。</p>
        <label>题干<textarea v-model="form.prompt" required maxlength="15000" rows="4" :readonly="readOnly || form.status === 'published'"></textarea></label>
        <label v-if="isShort">参考答案（仅后台）<textarea v-model="form.reference_answer" required maxlength="15000" rows="6" :readonly="readOnly"></textarea></label>
        <fieldset v-else :disabled="readOnly || form.status === 'published'">
          <legend>选项与正确答案</legend>
          <div v-for="(option, index) in form.options" :key="option.option_order" class="choice">
            <label class="correct"><input :type="form.question_type === 'multiple' ? 'checkbox' : 'radio'" name="correct-option"
              :checked="option.is_correct" @change="selectAnswer(option, $event)"> {{ letter(option.option_order) }}</label>
            <textarea v-model="option.content" required maxlength="15000" rows="2" :aria-label="'选项 ' + letter(option.option_order)"></textarea>
            <button v-if="!readOnly && form.options.length > 2" type="button" @click="form.options.splice(index, 1)">移除</button>
          </div>
          <button v-if="!readOnly && form.question_type !== 'judgment' && form.options.length < 6" type="button" @click="addOption">＋ 添加选项</button>
        </fieldset>
        <label>解析<textarea v-model="form.explanation" maxlength="15000" rows="4" :readonly="readOnly"></textarea></label>
        <label>标签<input v-model="form.tagsText" placeholder="多个标签用逗号分隔" :readonly="readOnly"></label>
        <label>来源<input v-model="form.reference_source" maxlength="2048" :readonly="readOnly"></label>
        <footer>
          <button type="button" :disabled="busy" @click="editorOpen = false">{{ readOnly ? '关闭' : '取消' }}</button>
          <button v-if="!readOnly" class="primary" :disabled="busy">{{ busy ? '保存中…' : '保存题目' }}</button>
        </footer>
      </form>
    </ElDialog>
    <QuestionImportDialog v-if="importOpen" @close="importOpen = false" @imported="load(1)" />
  </section>
</template>

<style scoped>
.question-page { color: #263348; }
header, .toolbar, .form-meta, .actions, .choice, footer, .pagination { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
header { margin-bottom: 22px; } header div { flex: 1 1 275px; }
h2 { margin: 0 0 8px; font-size: 24px; } header p { margin: 0; color: #657088; }
button, input, select, textarea { font: inherit; padding: 8px 10px; border: 1px solid #dfe3ec; border-radius: 7px; background: white; color: inherit; min-width: 0; }
button { cursor: pointer; } button:hover:not(:disabled) { border-color: #7461c3; } button:disabled { opacity: .55; cursor: default; }
.primary { background: #7461c3; color: white; border-color: #7461c3; }
.toolbar { margin-bottom: 15px; } .toolbar select, .form-meta select { max-width: min(320px, 85vw); }
.table-wrap { overflow: auto; background: white; border: 1px solid #e7eaf2; border-radius: 12px; }
table { width: 100%; min-width: 760px; border-collapse: collapse; text-align: left; }
th, td { padding: 12px 14px; border-bottom: 1px solid #eaedf3; } th { background: #faf9fe; white-space: nowrap; }
td:first-child { width: 37%; min-width: 200px; }
.prompt { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; text-align: left; padding: 0; border: 0; color: #5947ad; border-radius: 0; overflow-wrap: anywhere; }
.prompt:hover { text-decoration: underline; }
td small { display: block; margin-top: 4px; color: #657088; overflow-wrap: anywhere; }
.tags { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 230px; }
.badge { padding: 4px 6px; border-radius: 5px; background: #f1eefb; color: #6552b1; white-space: nowrap; }
.badge.published { background: #eaf7ee; color: #1f7547; }
.actions button { padding: 4px 7px; white-space: nowrap; }
.pagination, footer { justify-content: flex-end; margin-top: 12px; }
.pagination [aria-current="page"] { background: #7461c3; border-color: #7461c3; color: white; font-weight: 600; }
.error, .notice { padding: 12px; border-radius: 8px; color: #657088; background: #f5f4fb; }
.error { color: #a72540; background: #fff0f2; }
.editor, .editor label { display: grid; gap: 7px; }
.editor { gap: 14px; } .editor textarea { resize: vertical; }
.editor .correct { display: flex; align-items: center; }
.choice { margin: 8px 0; } .choice textarea { flex: 1 1 160px; }
fieldset { min-width: 0; margin: 0; border: 1px solid #e7eaf2; border-radius: 8px; }
</style>
