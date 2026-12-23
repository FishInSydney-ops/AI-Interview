<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { message, sessionEnded, useAccount } from '../account'
import { saveProfile, type StudentDetails } from '../api'
import PortalIcon from '../components/PortalIcon.vue'
import StudentAvatar from '../components/StudentAvatar.vue'
import ChangePassword from '../components/ChangePassword.vue'

const account = useAccount()
const router = useRouter()
const security = ref(false)
const busy = ref(false)
const error = ref('')
const saved = ref(false)
const draft = reactive({ nickname: '', phone: '', email: '' })
const fields = ['nickname', 'phone', 'email'] as const
const changes = computed(() => {
  const updates: Partial<StudentDetails> = {}
  for (const field of fields) {
    const value = draft[field].trim() || null
    if (value !== account.student?.[field]) updates[field] = value
  }
  return updates
})
const dirty = computed(() => Object.keys(changes.value).length > 0)
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: 'long', day: 'numeric',
})

function resetForm() {
  for (const field of fields) draft[field] = account.student?.[field] ?? ''
  saved.value = false
  error.value = ''
}
watch(() => account.student, (next, previous) => {
  if (!next || !previous || next.id !== previous.id) return resetForm()
  for (const field of fields) {
    if (draft[field] === (previous[field] ?? '')) draft[field] = next[field] ?? ''
  }
}, { immediate: true })

async function checkSession() {
  if (document.hidden || busy.value) return
  await account.refresh()
  if (account.restricted) await router.replace('/reset-password')
  else if (!account.unavailable && !account.student) {
    await router.replace({ path: '/login', query: { redirect: '/profile' } })
  }
}
onMounted(() => document.addEventListener('visibilitychange', checkSession))
onUnmounted(() => document.removeEventListener('visibilitychange', checkSession))

async function save() {
  if (busy.value || !dirty.value) return
  if (changes.value.phone && !/^\+?[0-9](?:[ -]?[0-9]){5,14}$/.test(changes.value.phone)) {
    return error.value = '手机号需为 6–15 位数字，可包含区号、空格或短横线。'
  }
  if (changes.value.email && !/^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/.test(changes.value.email)) {
    return error.value = '请输入有效的邮箱地址。'
  }
  busy.value = true
  error.value = ''
  try {
    account.setStudent(await saveProfile(changes.value))
    resetForm()
    saved.value = true
  } catch (cause) {
    if (sessionEnded(cause)) await router.replace({ path: '/login', query: { redirect: '/profile' } })
    else error.value = message(cause)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="profile">
    <div class="wrap">
      <h1>个人中心</h1>
      <div v-if="account.student" class="columns">
        <aside>
          <div class="identity">
            <StudentAvatar />
            <h2>{{ account.displayName }}</h2>
            <span class="badge">学员</span>
            <p>加入于 {{ dateFormat.format(new Date(account.student.created_at)) }}</p>
          </div>
          <nav aria-label="个人中心">
            <button :aria-pressed="!security" :disabled="busy" @click="security = false">
              <PortalIcon name="user" />个人信息<PortalIcon name="next" />
            </button>
            <button :aria-pressed="security" :disabled="busy" @click="security = true">
              <PortalIcon name="lock" />修改密码<PortalIcon name="next" />
            </button>
          </nav>
        </aside>
        <article>
          <h2>{{ security ? '修改密码' : '个人信息' }}</h2>
          <template v-if="security">
            <p>修改成功后，其他设备将退出登录，未使用的临时密码也将失效。</p>
            <ChangePassword class="password-form" />
          </template>
          <form v-else class="info" @submit.prevent="save" @input="error = ''; saved = false">
            <div class="ys-login-field">
              <label for="username">用户名 <small>注册后不可修改</small></label>
              <input id="username" class="ys-login-input" :value="account.student.username" readonly>
            </div>
            <div class="ys-login-field">
              <label for="nickname">昵称</label>
              <input id="nickname" v-model="draft.nickname" class="ys-login-input" :disabled="busy"
                placeholder="未设置时显示用户名" maxlength="128" autocomplete="nickname">
            </div>
            <div class="ys-login-field">
              <label for="phone">手机号</label>
              <input id="phone" v-model="draft.phone" class="ys-login-input" type="tel" :disabled="busy"
                placeholder="请输入手机号" maxlength="32" autocomplete="tel">
            </div>
            <div class="ys-login-field">
              <label for="email">邮箱</label>
              <input id="email" v-model="draft.email" class="ys-login-input" type="email" :disabled="busy"
                placeholder="请输入邮箱地址" maxlength="254" autocomplete="email">
            </div>
            <p>手机号和邮箱为选填资料，不用于登录或找回密码。</p>
            <div class="actions">
              <button type="submit" class="button primary" :disabled="!dirty || busy">{{ busy ? '保存中…' : '保存修改' }}</button>
              <button v-if="dirty" type="button" :disabled="busy" @click="resetForm">取消修改</button>
              <span v-if="saved" role="status"><PortalIcon name="check" />个人信息已保存</span>
            </div>
            <p v-if="error" class="ys-login-error" role="alert">{{ error }}</p>
          </form>
        </article>
      </div>
      <div v-else-if="account.unavailable" role="alert">
        个人信息加载失败，请检查网络后重试。
        <button class="button primary" @click="router.go(0)">重新加载</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.profile { background: var(--bg); padding: 32px 0 64px; min-height: 72vh; }
.wrap { max-width: 1040px; }
h1 { font-size: 24px; font-weight: 700; margin: 0 0 18px; color: var(--ink); }
h2 { margin: 0; font-size: 18px; font-weight: 700; color: var(--ink); }
.columns { display: grid; align-items: start; grid-template-columns: 270px 1fr; gap: 20px; }
aside, article { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); min-width: 0; overflow: hidden; }
.identity { text-align: center; padding: 36px 18px 18px; background: var(--ink) top/100% 76px no-repeat; }
.student-avatar { font-size: 32px; border: 3px solid var(--surface); }
.identity h2 { overflow-wrap: anywhere; margin: 12px 0 6px; font-size: 17px; }
.badge { display: inline-block; border-radius: var(--radius-sm); font-size: 11.5px; font-weight: 600; background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-border); padding: 2px 9px; }
p, small { color: var(--muted); font-size: 12.5px; margin: 10px 0 0; font-weight: 400; }
nav { margin: 0; border-top: 1px solid var(--line-soft); padding: 8px; display: grid; gap: 2px; }
nav button, .actions, [role=status] { display: flex; align-items: center; gap: 8px; }
nav button { padding: 11px 12px; font-size: 14px; border-radius: var(--radius-sm); border-left: 3px solid transparent; color: var(--muted); }
nav button:hover { background: var(--surface-subtle); color: var(--ink); }
nav button[aria-pressed=true] { color: var(--accent); font-weight: 600; background: var(--accent-soft); border-left-color: var(--accent); }
nav svg { font-size: 17px; }
nav svg:last-child { margin-left: auto; font-size: 13px; }
article { padding: 24px 28px; }
article h2 { padding-bottom: 14px; border-bottom: 1px solid var(--line-soft); }
.info { margin-top: 22px; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 18px; row-gap: 18px; }
.info :is(p, .actions) { grid-column: 1 / -1; margin: 0; }
.info p:not([role]) { margin-top: -8px; }
.info label { font-size: 13px; }
small { margin-left: 6px; font-size: 12px; color: var(--subtle); }
input[readonly] { background: var(--surface-subtle); color: var(--muted); }
.actions { gap: 14px; flex-wrap: wrap; border-top: 1px solid var(--line-soft); padding-top: 18px; font-size: 13.5px; }
button:disabled { opacity: .5; cursor: default; }
[role=status] { color: var(--success); gap: 4px; font-weight: 500; }
.password-form { margin-top: 20px; max-width: 400px; }
@media(max-width: 850px) {
  .profile { padding: 20px 0 36px; }
  .columns { grid-template-columns: 1fr; gap: 14px; }
  .identity { display: flex; align-items: center; gap: 12px; text-align: left; padding: 16px; background: var(--ink); color: #fff; }
  .identity h2 { font-size: 17px; margin: 0; color: #fff; }
  .identity p, nav svg:last-child { display: none; }
  .student-avatar { font-size: 22px; border-width: 2px; }
  nav { grid-template-columns: 1fr 1fr; padding: 6px; }
  nav button { justify-content: center; font-size: 13.5px; padding: 10px 4px; border-left: none; border-bottom: 2px solid transparent; }
  nav button[aria-pressed=true] { border-left: none; border-bottom-color: var(--accent); }
  article { padding: 18px; }
  h1 { margin-bottom: 14px; font-size: 22px; }
}
@media(max-width: 570px) {
  .info { grid-template-columns: 1fr; row-gap: 16px; }
  .actions { gap: 10px; }
}
</style>
