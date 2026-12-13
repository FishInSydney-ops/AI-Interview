<script setup lang="ts">
import {computed,onMounted,ref} from 'vue'
import {ElDialog,ElMessageBox,ElMessage} from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/message/style/css'
import {apiRequest} from '@yunshu/shared/api'
import {useAdminAuth} from '../stores/auth'
const auth=useAdminAuth(),can=(action:string)=>auth.session?.is_super||auth.session?.permissions.includes('course:'+action)
const base='/api/v1/admin/', rows=ref<any[]>([]),subjects=ref<any[]>([]),stages=ref<any[]>([]),page=ref(1),total=ref(0),keyword=ref(''),subject=ref(''),status=ref(''),deleted=ref(false),busy=ref(false),error=ref(''),editing=ref(false),form=ref<any>({}),importOpen=ref(false),preview=ref<any>(null),file=ref<File|null>(null),importMessage=ref('')
const totalPages = computed(() => Math.ceil(total.value / 20))
const firstPages = computed(() => Array.from({ length: Math.min(5, totalPages.value) }, (_, i) => i + 1))
const jumpPage = ref('')
const coverPreview = ref<{ title: string; url: string } | null>(null)
const coverPreviewOpen = ref(false)
const coverPreviewFailed = ref(false)
const failedCovers = ref<Record<string, boolean>>({})

function formatDuration(minutes: number | null | undefined) {
  if (minutes == null) return '—'
  return `${Math.floor(minutes / 60)}h ${minutes % 60}min`
}

async function goToPage(target: number) {
  if (busy.value || target === page.value) return
  await run(async () => {
    page.value = target
    await load()
  })
}

async function jumpToPage() {
  const value = jumpPage.value.trim()
  const target = Number(value)
  if (!/^\d+$/.test(value) || !Number.isSafeInteger(target) || target < 1 || target > totalPages.value) {
    error.value = totalPages.value ? `请输入 1 至 ${totalPages.value} 之间的整数页码` : '暂无可跳转的页面'
    return
  }
  await goToPage(target)
}

function previewCover(row: any) {
  if (!row.cover_url || failedCovers.value[row.cover_url]) return
  coverPreview.value = { title: row.title, url: row.cover_url }
  coverPreviewFailed.value = false
  coverPreviewOpen.value = true
}

const availableStages=computed(()=>stages.value.filter(s=>s.subject_id===Number(form.value.subject_id)))
async function run(fn:()=>Promise<void>){if(busy.value)return;busy.value=true;error.value='';try{await fn()}catch(e){error.value=e instanceof Error?e.message:'操作失败'}finally{busy.value=false}}
async function load(){const q=new URLSearchParams({page:String(page.value),page_size:'20',keyword:keyword.value,deleted:String(deleted.value)});if(subject.value)q.set('subject_id',subject.value);if(status.value)q.set('status',status.value);const data=await apiRequest<any>(base+'courses?'+q);rows.value=data.items;total.value=data.total;jumpPage.value=String(page.value)}
async function refresh(){await run(load)}
async function loadOptions(){const options=await apiRequest<any>(base+'course-options');subjects.value=options.subjects;stages.value=options.stages}
function edit(row?:any){form.value=row?{...row,subject_ids:row.linked_subjects.map((s:any)=>s.id)}:{title:'',course_url:'',total_episodes:1,status:'unpublished',cover_url:'',duration_minutes:null,description:'',subject_id:subjects.value[0]?.id,stage_id:null,subject_ids:[]};editing.value=true}
async function save(){await run(async()=>{const f=form.value;const body={title:f.title,course_url:f.course_url,total_episodes:Number(f.total_episodes),status:f.status,cover_url:f.cover_url||null,duration_minutes:f.duration_minutes===''?null:f.duration_minutes,description:f.description||null,subject_ids:f.subject_ids.filter((id:number)=>id!==Number(f.subject_id)),...(f.id?{expected_updated_at:f.updated_at}:{stage_id:Number(f.stage_id)})};await apiRequest(base+'courses'+(f.id?'/'+f.id:''),{method:f.id?'PATCH':'POST',body:JSON.stringify(body)});editing.value=false;await load();ElMessage.success('课程已保存')})}
async function publish(row:any){await run(async()=>{await apiRequest(base+'courses/'+row.id,{method:'PATCH',body:JSON.stringify({status:row.status==='published'?'unpublished':'published',expected_updated_at:row.updated_at})});await load()})}
async function remove(row:any){try{const impact=await apiRequest<any>(base+'courses/'+row.id+'/deletion-impact');await ElMessageBox.confirm(`此课程被 ${impact.affected_route_count} 条有效路线引用，删除后暂时隐藏引用，学习进度保留。可在回收站恢复。`,'删除课程',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'});await run(async()=>{await apiRequest(base+'courses/'+row.id,{method:'DELETE'});await load()})}catch(e){if(e!=='cancel'&&e!=='close')error.value=e instanceof Error?e.message:'操作失败'}}
async function restore(row:any){await run(async()=>{await apiRequest(base+'courses/'+row.id+'/restorations',{method:'POST',body:'{}'});await load()})}
async function parseFile(){if(!file.value)return;await run(async()=>{preview.value=null;importMessage.value='正在核对Excel和分集数，可能需要等待约两分钟…';preview.value=await apiRequest<any>(base+'course-import-previews',{method:'POST',headers:{'X-File-Name':encodeURIComponent(file.value!.name)},body:file.value,signal:AbortSignal.timeout(180000)});importMessage.value='请核对下方预览，再确认导入。'})}
async function confirmImport(){await run(async()=>{const data=await apiRequest<any>(base+'course-imports',{method:'POST',body:JSON.stringify({preview_token:preview.value.preview_token})});preview.value=null;importMessage.value=`已新增 ${data.created_count} 门课程；执行时重复跳过 ${data.duplicate_count}，待补 ${data.invalid_count}。全部为未上架。`;await loadOptions();page.value=1;await load()})}
function choose(event:Event){file.value=(event.target as HTMLInputElement).files?.[0]??null;preview.value=null;importMessage.value=''}
onMounted(()=>run(async()=>{await loadOptions();await load()}))
</script>
<template><section class="course-panel"><header><div><h2>B站课程库</h2><p>维护课程内容、学科归属、分集数与发布状态</p></div><button :disabled="busy" @click="deleted=!deleted;page=1;refresh()">{{deleted?'返回课程':'回收站'}}</button><button v-if="can('create')&&!deleted" :disabled="busy" @click="importOpen=true;preview=null;importMessage=''">Excel 批量导入</button><button v-if="can('create')&&!deleted" class="primary" :disabled="busy" @click="edit()">＋ 新增课程</button></header><form class="filters" @submit.prevent="page=1;refresh()"><input v-model="keyword" placeholder="搜索课程名称" aria-label="课程关键词" maxlength="255"><select v-model="subject" aria-label="学科筛选"><option value="">全部学科</option><option v-for="s in subjects" :value="s.id">{{s.name}}</option></select><select v-model="status" aria-label="发布状态"><option value="">全部状态</option><option value="published">已上架</option><option value="unpublished">未上架</option></select><button :disabled="busy">查询</button><button type="button" :disabled="busy" @click="keyword='';subject='';status='';page=1;refresh()">重置</button></form><p v-if="error" role="alert" class="error">{{error}}</p><p v-if="busy" role="status">正在处理，请稍候…</p><div class="table-wrap"><table><thead><tr><th>序号</th><th>封面</th><th>课程名称</th><th>所属学科 / 阶段</th><th>时长 / 集数</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="(r,index) in rows" :key="r.id"><td class="course-index">{{(page-1)*20+index+1}}</td><td><button type="button" class="cover" :disabled="!r.cover_url || failedCovers[r.cover_url]" :aria-label="`查看《${r.title}》封面大图`" @click="previewCover(r)"><span v-if="!r.cover_url || failedCovers[r.cover_url]" class="cover-placeholder">暂无封面</span><img v-else :src="r.cover_url" :alt="`${r.title}封面`" loading="lazy" referrerpolicy="no-referrer" @error="failedCovers[r.cover_url]=true"><span v-if="r.cover_url && !failedCovers[r.cover_url]" class="cover-hint">点击预览</span></button></td><td class="course-name"><a :href="r.course_url" target="_blank" rel="noopener noreferrer">{{r.title}} ↗</a><small>来源：B站</small></td><td class="ownership"><strong>{{r.subject_name}}</strong><small>{{r.stage_name}}</small><span v-for="s in r.linked_subjects" class="tag">关联：{{s.name}}</span><small v-if="r.subject_deleted_at||r.stage_deleted_at" class="warning">所属学科或阶段已删除，请先恢复父级</small></td><td>{{formatDuration(r.duration_minutes)}}<br><small>{{r.total_episodes}} 集</small></td><td><span class="tag" :class="{published:r.status==='published'}">{{r.status==='published'?'已上架':'未上架'}}</span></td><td><div class="actions" v-if="!deleted"><button v-if="can('edit')" :disabled="busy" @click="edit(r)">编辑</button><button v-if="can('edit')" :disabled="busy" @click="publish(r)">{{r.status==='published'?'下架':'上架'}}</button><button v-if="can('delete')" :disabled="busy" @click="remove(r)">删除</button></div><button v-else-if="can('delete')" :disabled="busy" @click="restore(r)">恢复</button></td></tr></tbody></table><p v-if="!busy&&!rows.length" class="empty">暂无匹配课程</p></div><footer class="pagination">
  <span class="page-summary">共 {{total}} 门课程 · 共 {{totalPages}} 页 · 当前第 {{totalPages ? page : 0}} 页</span>
  <nav class="page-buttons" aria-label="课程分页">
    <button :disabled="busy || page <= 1" @click="goToPage(page - 1)">上一页</button>
    <button v-for="n in firstPages" :key="n" :disabled="busy" :class="{ active: page === n }" :aria-label="`第 ${n} 页`" :aria-current="page === n ? 'page' : undefined" @click="goToPage(n)">{{n}}</button>
    <span v-if="totalPages > 6" class="page-ellipsis" aria-label="中间页码已折叠">....</span>
    <button v-if="totalPages > 5" :disabled="busy" :class="{ active: page === totalPages }" :aria-label="`第 ${totalPages} 页`" :aria-current="page === totalPages ? 'page' : undefined" @click="goToPage(totalPages)">{{totalPages}}</button>
    <button :disabled="busy || page >= totalPages" @click="goToPage(page + 1)">下一页</button>
  </nav>
  <form class="page-jump" @submit.prevent="jumpToPage">
    <label for="course-page-jump">跳至</label>
    <input id="course-page-jump" v-model="jumpPage" type="text" inputmode="numeric" pattern="[0-9]+" aria-label="跳转页码" :disabled="busy || !totalPages" required>
    <span>页</span>
    <button :disabled="busy || !totalPages">跳转</button>
  </form>
</footer>
<ElDialog v-model="coverPreviewOpen" :title="coverPreview?.title || '课程封面'" width="min(1000px,94vw)" class="course-cover-dialog">
  <div class="cover-preview"><p v-if="coverPreviewFailed" role="status">封面加载失败，请关闭后重试。</p><img v-else-if="coverPreview" :src="coverPreview.url" :alt="`${coverPreview.title}封面大图`" referrerpolicy="no-referrer" @error="coverPreviewFailed=true"></div>
</ElDialog>
<ElDialog v-model="editing" :title="form.id?'编辑课程':'新增课程'" width="min(720px,94vw)" :close-on-click-modal="false"><form class="course-form" @submit.prevent="save"><p v-if="error" role="alert" class="error">{{error}}</p><label>课程名称<input v-model="form.title" required maxlength="255"></label><label>播放链接<input v-model="form.course_url" type="url" required maxlength="2048"></label><div class="form-row"><label>归属学科<select v-model="form.subject_id" :disabled="!!form.id" required @change="form.stage_id=null;form.subject_ids=[]"><option v-for="s in subjects" :value="s.id">{{s.name}}</option></select></label><label>归属阶段<select v-model="form.stage_id" :disabled="!!form.id" required><option :value="null" disabled>请选择阶段</option><option v-for="s in availableStages" :value="s.id">{{s.name}}</option></select></label></div><small v-if="form.id">录入后归属不可变更。需要调整时删除后重新录入，原学习进度不会转移。</small><label>跨学科关联<select v-model="form.subject_ids" multiple size="4"><option v-for="s in subjects.filter(s=>s.id!==Number(form.subject_id))" :value="s.id">{{s.name}}</option></select></label><div class="form-row"><label>视频总集数<input v-model.number="form.total_episodes" type="number" min="1" max="100000" required></label><label>时长（分钟）<input v-model.number="form.duration_minutes" type="number" min="0" max="10000000"></label><label>发布状态<select v-model="form.status"><option value="unpublished">未上架</option><option value="published">已上架</option></select></label></div><label>封面链接<input v-model="form.cover_url" type="url" maxlength="2048"></label><label>课程描述<textarea v-model="form.description" maxlength="5000"></textarea></label><footer><button type="button" :disabled="busy" @click="editing=false">取消</button><button class="primary" :disabled="busy">保存</button></footer></form></ElDialog>
<ElDialog v-model="importOpen" title="Excel 批量导入B站课程" width="min(1080px,96vw)" :close-on-click-modal="false" :show-close="!busy"><p>使用 <b>B站-课程数据文件.xlsx</b>，列名保持：课程名称、所属学科、来源、时长（分钟）、BV号、封面、播放链接。</p><p>多个学科用逗号分隔，首个为归属，其余为关联；名称与学科管理精确匹配，不存在时新增同名学科。每合集独立阶段。可增补“视频总集数”和“阶段”列；无集数时查询B站，失败行不导入。</p><input type="file" accept=".xlsx" :disabled="busy" @change="choose"><button :disabled="busy||!file" @click="parseFile">上传并预览</button><p v-if="error" role="alert" class="error">{{error}}</p><p role="status">{{importMessage}}</p><template v-if="preview"><p>可导入 {{preview.ready_count}} · 重复 {{preview.duplicate_count}} · 待补 {{preview.invalid_count}}；预览30分钟有效，服务重启需重新上传。</p><div class="preview-table"><table><thead><tr><th>行号</th><th>课程</th><th>学科名</th><th>集数</th><th>结果</th></tr></thead><tbody><tr v-for="r in preview.rows" :key="r.row"><td>{{r.row}}</td><td>{{r.title}}</td><td>{{r.subjects?.join('、')}}</td><td>{{r.episodes??'—'}}</td><td>{{r.message}}<small v-if="r.new_subjects?.length">将新增学科：{{r.new_subjects.join('、')}}</small></td></tr></tbody></table></div><footer><button class="primary" :disabled="busy||!preview.ready_count" @click="confirmImport">确认导入可用行（未上架）</button></footer></template></ElDialog>
</section></template>
<style scoped>.course-panel{background:white;border:1px solid #e5e8f0;border-radius:12px;padding:26px;color:#29364b}header,.filters,footer{display:flex;align-items:center;gap:12px;flex-wrap:wrap}header{margin-bottom:24px}header>div{flex:1}h2{margin:0;font-size:23px}header p,small{color:#8a93a4;font-size:13px}button{padding:8px 12px;border:1px solid #dfe2ec;background:white;color:#7164b0;border-radius:6px;cursor:pointer}button:disabled{opacity:.45;cursor:default}.primary{background:#7c6fcd;color:white;border-color:#7c6fcd}input,select,textarea{padding:10px;border:1px solid #dfe3ed;border-radius:6px;font:inherit;min-width:0}.filters{margin-bottom:24px}.filters input{min-width:230px}.filters select{max-width:280px}.table-wrap{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px}td,th{padding:15px 12px;border-bottom:1px solid #edf0f6;text-align:left}th{background:#f8f9fc;color:#7b8699;white-space:nowrap}.cover{width:184px;height:104px;padding:0;overflow:hidden;border:0;background:#f0eef9;border-radius:7px;position:relative;display:grid;place-items:center;color:#b7afd6}.cover img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;border-radius:7px}.course-name{min-width:200px;max-width:320px}.course-name a{color:#33435e;line-height:1.6;text-decoration:none}.course-name a:hover{color:#7c6fcd}.course-name small,.ownership small{display:block;margin-top:6px}.ownership{min-width:180px;max-width:300px;line-height:1.6}.tag{display:inline-block;white-space:nowrap;color:#8a839a;background:#f4f2f8;padding:3px 7px;border-radius:4px;font-size:12px;margin:3px}.published{color:#39845e;background:#edf8f1}.actions{display:flex;gap:6px;white-space:nowrap}.actions button{padding:6px}.course-panel>footer{justify-content:flex-end;margin-top:24px}.course-panel>footer .page-summary{margin-right:auto;color:#8992a2}.course-form{display:grid;gap:18px}.course-form label{display:grid;gap:7px}.form-row{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px}.course-form textarea{min-height:80px}.course-form footer{justify-content:flex-end}.error{background:#fff0f2;color:#b73a4e;padding:12px;border-radius:6px}.warning{color:#c3863c}.empty{padding:40px;text-align:center;color:#97a0af}.preview-table{max-height:45vh;overflow:auto}.preview-table td{overflow-wrap:anywhere}.preview-table small{display:block}.preview-table th{position:sticky;top:0}@media(max-width:700px){.course-panel{padding:16px}.form-row{grid-template-columns:1fr}header>div{flex-basis:100%}.filters>*{flex:1}}

.course-index{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums;color:#53617b}
.cover:disabled{opacity:1;background:#f0eef9;color:#9a92b5}
.cover:focus-visible{outline:3px solid #7c6fcd;outline-offset:3px}
.cover-hint{position:absolute;inset:auto 0 0;background:rgb(31 32 53 / 65%);color:white;font-size:12px;padding:5px;opacity:0;transition:opacity .15s}
.cover:hover .cover-hint,.cover:focus-visible .cover-hint{opacity:1}
.cover-placeholder{font-size:13px}
.cover-preview{display:grid;place-items:center;min-height:160px;background:#f6f7fb;border-radius:8px;overflow:hidden}
.cover-preview img{display:block;max-width:100%;max-height:70vh;object-fit:contain}
.page-buttons,.page-jump{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.page-buttons button{min-width:36px;font-variant-numeric:tabular-nums}
.page-buttons .active{background:#7c6fcd;color:#fff;border-color:#7c6fcd}
.page-ellipsis{padding:0 5px;color:#8992a2}
.page-jump input{width:68px;text-align:center;padding:8px}
.page-jump label,.page-jump span{font-size:14px;color:#788397}
@media(max-width:900px){.pagination .page-summary{flex-basis:100%}.pagination{justify-content:flex-start}}
</style>
