<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElDialog, ElMessageBox } from 'element-plus'
import { interviews, parseTags, type Candidate, type InterviewOptions } from '../api/interviews'
import { difficulties, type Difficulty } from '../api/questions'

const props = defineProps<{ options: InterviewOptions; initialSubject: number | '' }>()
const emit = defineEmits<{ close: []; imported: [] }>()
const open = ref(true)
const subject = ref(props.initialSubject)
const file = ref<File>()
const rows = ref<Candidate[]>([])
const token = ref('')
const filter = ref('')
const current = ref<Candidate>()
const topic = ref('')
const difficulty = ref<Difficulty>('medium')
const tags = ref('')
const busy = ref(false)
const modified = new Set<number>()
const error = ref('')
const result = ref('')
const selected = computed(() => rows.value.filter(row => row.selected))
const needsReview = (row: Candidate) => row.review || !row.reference_answer?.trim() || !row.prompt.trim() ||
  row.prompt.length > 2000 || row.reference_answer.length > 15000
const visible = computed(() => rows.value.filter(row =>
  filter.value === 'review' ? needsReview(row) : filter.value === 'duplicate' ? row.duplicate :
  filter.value === 'selected' ? row.selected : true))

async function discard() {
  if (!rows.value.some(row => modified.has(row.seq))) return true
  try {
    await ElMessageBox.confirm('尚有未提交的修改，确定放弃吗？', '放弃修改', { confirmButtonText: '放弃', cancelButtonText: '继续核对' })
    return true
  } catch { return false }
}

async function close() {
  if (!busy.value && await discard()) open.value = false
}

async function restart() {
  if (!(await discard())) return
  rows.value = []
  current.value = undefined
  file.value = undefined
  error.value = result.value = token.value = ''
  modified.clear()
}

function pick(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
  result.value = error.value = ''
}

async function preview() {
  if (!file.value || !subject.value || busy.value) return
  if (!/\.pdf$/i.test(file.value.name) || file.value.size > 20 * 1024 * 1024 || !file.value.size) {
    error.value = '请选择不超过 20 MB 的非空 PDF 文件'
    return
  }
  busy.value = true
  error.value = result.value = ''
  try {
    const data = await interviews.preview(subject.value, file.value)
    modified.clear()
    token.value = data.preview_token
    rows.value = data.rows.map(row => ({ ...row, selected: false }))
    let remaining = 500
    for (const row of rows.value) {
      if (!row.duplicate && !needsReview(row) && remaining > 0) {
        row.selected = true
        remaining--
      }
    }
    filter.value = ''
    current.value = rows.value[0]
  } catch (e) { error.value = e instanceof Error ? e.message : '解析失败' }
  finally { busy.value = false }
}

function selectVisible() {
  let remaining = 500 - selected.value.length
  for (const row of visible.value) {
    if (!row.selected && !row.duplicate && remaining > 0) {
      row.selected = true
      remaining--
    }
  }
}

async function submit() {
  if (busy.value || !selected.value.length) return
  result.value = error.value = ''
  const invalid = selected.value.find(r => !r.prompt.trim() || r.prompt.length > 2000 || (r.reference_answer?.length ?? 0) > 15000)
  if (invalid) {
    current.value = invalid
    filter.value = ''
    error.value = `请检查第 ${invalid.seq} 题。题干须为 1 至 2000 字，参考答案最多 15000 字。`
    return
  }
  busy.value = true
  try {
    const data = await interviews.confirm({
      preview_token: token.value, topic: topic.value.trim() || null, difficulty: difficulty.value, tags: parseTags(tags.value),
      rows: selected.value.map(({ seq, prompt, reference_answer }) => ({ seq, prompt, reference_answer })),
    })
    rows.value = rows.value.filter(row => !row.selected)
    if (!rows.value.length) {
      file.value = undefined
      topic.value = tags.value = ''
      difficulty.value = 'medium'
    }
    filter.value = ''
    current.value = rows.value[0]
    if (!rows.value.length) modified.clear()
    result.value = `本批已保存 ${data.created_count} 道草稿，跳过 ${data.duplicate_count} 道重复题。`
    emit('imported')
  } catch (e) { error.value = e instanceof Error ? e.message : '导入失败' }
  finally { busy.value = false }
}
</script>

<template>
  <ElDialog v-model="open" title="导入面试题 · PDF" :width="rows.length ? 'min(1080px, 96vw)' : 'min(570px, 94vw)'"
    top="5vh" :close-on-click-modal="false" :show-close="!busy" :before-close="close" @closed="emit('close')">
    <p v-if="result" class="success" role="status">{{ result }}</p>
    <fieldset :disabled="busy">
      <template v-if="!rows.length">
        <p>每次选择一份可复制文字的 PDF，最大 20 MB、400 页。按标题、编号和问答标记切题，图片与扫描件不做文字识别。</p>
        <label>所属方向<select v-model="subject" required>
          <option disabled value="">请选择学科</option>
          <option v-for="s in options.subjects" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label>
        <label>面试题文件<input type="file" accept="application/pdf,.pdf" @change="pick"></label>
      </template>
      <template v-else>
        <div class="bar summary">
          <strong>{{ file?.name }}</strong>{{ ((file?.size ?? 0) / 1024 / 1024).toFixed(2) }} MB · {{ options.subjects.find(s => s.id === subject)?.name }}
          <button @click="restart">重新选择</button>
        </div>
        <p>预览有效 30 分钟。确认前可修改题干和答案，入库后仅可改主题与难度。疑似章节、缺答案及重复题默认不选，请对照原文检查图表和代码。</p>
        <div class="bar labels">
          <label>统一主题<input v-model="topic" list="batch-topics" maxlength="128" placeholder="选择或输入，留空为未分类"></label>
          <datalist id="batch-topics"><option v-for="t in options.topics" :key="t.name" :value="t.name" /></datalist>
          <label>统一难度<select v-model="difficulty"><option v-for="(d,k) in difficulties" :key="k" :value="k">{{ d }}</option></select></label>
          <label>统一标签<input v-model="tags" placeholder="多个标签用逗号分隔"></label>
        </div>
        <div class="bar">
          <select v-model="filter" aria-label="筛选候选题" @change="current = visible[0]">
            <option value="">全部候选（{{ rows.length }}）</option>
            <option value="selected">已勾选（{{ selected.length }}）</option>
            <option value="review">待核对（{{ rows.filter(needsReview).length }}）</option>
            <option value="duplicate">预览重复（{{ rows.filter(r => r.duplicate).length }}）</option>
          </select>
          <button @click="selectVisible">勾选筛选结果（去重）</button>
          <button @click="rows.forEach(r => r.selected = false)">清空勾选</button>
          <span>已选 {{ selected.length }} / 500 题，可分批提交</span>
        </div>
        <div class="review">
          <div class="list">
            <div v-for="row in visible" :key="row.seq" class="candidate" :class="{ active: current === row }">
              <input v-model="row.selected" type="checkbox" :disabled="!row.selected && selected.length >= 500" :aria-label="'勾选第' + row.seq + '题'">
              <button @click="current = row">
                <small>第 {{ row.seq }} 题 · 第 {{ row.page }} 页
                  <b v-if="row.duplicate">预览重复</b>
                  <b v-if="!row.reference_answer?.trim()">缺答案</b>
                  <b v-if="row.review">请核对</b>
                </small>
                <span>{{ row.prompt || '题干为空' }}</span>
              </button>
            </div>
            <p v-if="!visible.length">当前筛选没有题目</p>
          </div>
          <div v-if="current" class="correction">
            <strong>第 {{ current.seq }} 题 · PDF 第 {{ current.page }} 页</strong>
            <label>题干<textarea v-model="current.prompt" rows="3" maxlength="2000" @input="modified.add(current.seq)" /></label>
            <label>参考答案（选填）<textarea v-model="current.reference_answer" rows="7" maxlength="15000" @input="modified.add(current.seq)" /></label>
            <small>确认时按最终内容和原 PDF 题序重新去重，不覆盖已有题目。</small>
          </div>
        </div>
      </template>
    </fieldset>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <template #footer>
      <footer class="bar">
        <button :disabled="busy" @click="close">关闭</button>
        <button v-if="rows.length" class="primary" :disabled="busy || !selected.length" @click="submit">{{ busy ? '正在保存…' : '确认导入 ' + selected.length + ' 题' }}</button>
        <button v-else class="primary" :disabled="busy || !subject || !file" @click="preview">{{ busy ? '正在解析 PDF…' : '检查并预览' }}</button>
      </footer>
    </template>
  </ElDialog>
</template>

<style scoped src="../interviews.css"></style>
<style scoped>
fieldset { display: grid; min-width: 0; gap: 14px; border: none; margin: 0; padding: 0; }
p { line-height: 1.6; margin: 0; }
.summary strong { overflow-wrap: anywhere; }
.summary button { margin-left: auto; }
.labels label:not(:nth-of-type(2)) { flex: 1 1 180px; }
.review { display: grid; grid-template-columns: 38% 1fr; border: 1px solid #e2e6ef; border-radius: 10px; overflow: hidden; }
.list, .correction { max-height: 45vh; overflow: auto; }
.list { border-right: 1px solid #e2e6ef; }
.candidate { display: flex; align-items: center; gap: 10px; padding: 12px; border-bottom: 1px solid #edf0f5; }
.active { background: #f2efff; box-shadow: inset 3px 0 #7461c3; }
.candidate button { flex: 1; padding: 0; line-height: 1.5; text-align: left; border: 0; background: transparent; }
.candidate span { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
small { color: #69758c; }
b { margin-left: 6px; color: #98571a; }
.correction { display: grid; gap: 10px; padding: 15px; min-width: 0; }
.success { color: #22744c; background: #edf8f0; padding: 10px; margin-bottom: 12px; }
@media(max-width: 700px) { .review { grid-template-columns: 1fr; } .list { max-height: 22vh; } }
</style>
