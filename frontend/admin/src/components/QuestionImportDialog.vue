<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElDialog } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import { questionsApi, kinds, type ImportPreview } from '../api/questions'

const emit = defineEmits<{ close: []; imported: [] }>()
const open = ref(true)
const file = ref<File | null>(null)
const busy = ref(false)
const error = ref('')
const result = ref('')
const preview = ref<ImportPreview | null>(null)
const filter = ref('')
const stateNames = { ready: '可导入', duplicate: '重复', invalid: '无效' }
const rows = computed(() => preview.value?.rows.filter(row => !filter.value || row.state === filter.value) ?? [])

function selectFile(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0] ?? null
  preview.value = null
  error.value = ''
  result.value = ''
}

async function readFile() {
  if (!file.value || busy.value) return
  error.value = ''
  result.value = ''
  preview.value = null
  if (!file.value.name.toLowerCase().endsWith('.xlsx') || file.value.size > 5 * 1024 * 1024) {
    error.value = '请选择不超过 5 MB 的 .xlsx 文件'
    return
  }
  busy.value = true
  try {
    preview.value = await questionsApi.preview(file.value)
    filter.value = ''
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '预览失败'
  } finally {
    busy.value = false
  }
}

async function confirm() {
  const token = preview.value?.preview_token
  if (!token || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const imported = await questionsApi.confirm(token)
    result.value = `已入库 ${imported.created_count} 题；跳过重复 ${imported.duplicate_count} 题、无效 ${imported.invalid_count} 题。`
    preview.value = null
    emit('imported')
  } catch (reason) {
    preview.value = null
    error.value = reason instanceof Error ? reason.message : '导入失败，请重新预览'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <ElDialog v-model="open" title="导入 Excel 题库" width="min(1020px, 94vw)" :close-on-click-modal="false"
    :show-close="!busy" :close-on-press-escape="!busy" @closed="emit('close')">
    <p>选择「文档数据」中的题库 Excel。学科和阶段须与现有名称完全一致；有效题目以草稿入库，重复或无效行不会写入。</p>
    <form class="import-controls" @submit.prevent="readFile">
      <input type="file" accept=".xlsx" aria-label="题库 Excel 文件" :disabled="busy" @change="selectFile">
      <button :disabled="busy || !file">检查并预览</button>
    </form>
    <p v-if="busy" role="status">正在处理文件…</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="result" class="result" role="status">{{ result }}</p>
    <template v-if="preview">
      <div class="import-controls summary">
        <strong>可导入 {{ preview.ready_count }} · 重复 {{ preview.duplicate_count }} · 无效 {{ preview.invalid_count }}</strong>
        <select v-model="filter" aria-label="筛选导入预览">
          <option value="">全部</option>
          <option v-for="(name, state) in stateNames" :key="state" :value="state">{{ name }}</option>
        </select>
      </div>
      <div class="preview-table">
        <table>
          <thead><tr><th>行号</th><th>题干</th><th>归属</th><th>结果</th></tr></thead>
          <tbody>
            <tr v-for="(row, index) in rows" :key="row.row + ':' + index">
              <td>{{ row.row }}</td>
              <td>{{ row.question_type ? kinds[row.question_type] + ' · ' : '' }}{{ row.prompt || '—' }}</td>
              <td>{{ row.subject }} / {{ row.stage }}</td>
              <td><strong>{{ stateNames[row.state] }}</strong><br>{{ row.message }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!rows.length">没有符合条件的行。</p>
      </div>
    </template>
    <template #footer>
      <button :disabled="busy" @click="open = false">关闭</button>
      <button v-if="preview?.preview_token" class="primary" :disabled="busy" @click="confirm">确认导入 {{ preview.ready_count }} 题</button>
    </template>
  </ElDialog>
</template>

<style scoped>
.import-controls { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.summary { margin: 16px 0 10px; justify-content: space-between; }
.preview-table { max-height: 46vh; overflow: auto; border: 1px solid #e7eaf2; border-radius: 8px; }
table { width: 100%; border-collapse: collapse; text-align: left; }
th, td { padding: 9px 11px; border-bottom: 1px solid #eaedf3; overflow-wrap: anywhere; }
th { position: sticky; top: 0; background: #f6f5fc; white-space: nowrap; }
td:nth-child(2) { min-width: 145px; width: 40%; }
.preview-table p { padding: 10px; }
button, select { font: inherit; padding: 7px 10px; border: 1px solid #dfe3ec; border-radius: 7px; background: white; color: #263348; }
button { cursor: pointer; margin-left: 5px; }
button:disabled { opacity: .5; cursor: default; }
.primary { background: #7461c3; color: white; border-color: #7461c3; }
.error, .result { padding: 9px; border-radius: 7px; }
.error { background: #fff0f2; color: #a72540; }
.result { background: #edf8f0; color: #22744c; }
</style>
