<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AuthLayout from '@yunshu/shared/AuthLayout.vue'
import '@yunshu/shared/auth-form.css'
import PasswordField from '../components/PasswordField.vue'
import { message, useAccount } from '../account'
import { login, register } from '../api'
import { selectionId } from '../learning'

const props = defineProps<{ registering?: boolean }>()
const account = useAccount()
const router = useRouter()
const route = useRoute()
const redirect = route.query.redirect
const selection = {
  subject_id: selectionId(route.query.subject_id),
  route_id: selectionId(route.query.route_id),
}
const practiceQuery = {
  stage_id: selectionId(route.query.stage_id),
  subject_id: selectionId(route.query.subject_id),
  question_id: selectionId(route.query.question_id),
  ...(route.query.mode === 'random' || route.query.mode === 'mistake' ? { mode: String(route.query.mode) } : {}),
  ...(route.query.continue === 'true' ? { continue: 'true' } : {}),
  ...(route.query.order === 'sequential' || route.query.order === 'random' ? { order: String(route.query.order) } : {}),
}
const destination = redirect === '/routes' ? { path: '/routes', query: selection }
  : redirect === '/practice' ? { path: '/practice', query: practiceQuery }
  : redirect === '/questions' ? { path: '/questions', query: { subject_id: selection.subject_id, stage_id: practiceQuery.stage_id } }
  : redirect === '/mistakes' ? '/mistakes'
  : redirect === '/profile' ? '/profile' : '/'
const query = redirect === '/routes' ? { redirect, ...selection }
  : redirect === '/practice' ? { redirect, ...practiceQuery }
  : redirect === '/questions' ? { redirect, subject_id: selection.subject_id, stage_id: practiceQuery.stage_id }
  : redirect === '/mistakes' ? { redirect }
  : redirect === '/profile' ? { redirect } : {}
const username = ref(account.registeredName)
const password = ref('')
const confirmation = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref(account.registeredName ? '注册成功，请输入密码登录。' : '')
account.registeredName = ''

async function submit() {
  if (busy.value) return
  notice.value = ''
  const name = username.value.trim()
  if (!name) return error.value = '请输入用户名。'
  if (props.registering) {
    if (!/^[A-Za-z0-9_\u4e00-\u9fff-]{1,64}$/.test(name)) return error.value = '用户名仅支持中文、字母、数字、下划线和短横线。'
    if (Array.from(password.value).length < 8 || !password.value.trim()) return error.value = '请设置 8–128 位密码，不能全为空格。'
    if (password.value !== confirmation.value) return error.value = '两次输入的密码不一致。'
  }
  busy.value = true
  error.value = ''
  try {
    if (props.registering) {
      const result = await register(name, password.value)
      account.registeredName = result.username
      await router.replace({ path: '/login', query })
    } else {
      const session = await login(name, password.value)
      account.guidePending = session.purpose === 'normal'
      account.notifySessionChange()
      await router.replace(session.purpose === 'password_reset' ? '/reset-password' : destination)
    }
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AuthLayout :class="{ registration: registering }" audience="学员端" :title="registering ? '学员注册' : '欢迎回来'" back-href="/home"
    :description="registering ? '用户名注册后不可修改，昵称可在个人中心修改。' : '登录你的账户，继续自己的学习旅程。'">
    <form class="ys-login-form" @submit.prevent="submit">
      <p v-if="error" class="ys-login-error" role="alert">{{ error }}</p>
      <p v-else-if="notice" class="ys-login-error ys-login-info" role="status">{{ notice }}</p>
      <div class="ys-login-field">
        <label for="student-username">用户名</label>
        <input id="student-username" v-model="username" class="ys-login-input" type="text" :disabled="busy"
          :placeholder="registering ? '中文、字母、数字、下划线或短横线' : '请输入用户名'"
          autocomplete="username" maxlength="64" required>
      </div>
      <PasswordField id="student-password" v-model="password" :current="!registering" :show-strength="registering" :disabled="busy"
        :label="registering ? '设置密码' : '密码'" :placeholder="registering ? '请输入 8–128 位密码' : '请输入密码'" />
      <PasswordField v-if="registering" id="confirm-password" v-model="confirmation" label="确认密码"
        placeholder="请再次输入密码" :disabled="busy" />
      <div v-if="!registering" class="ys-login-options">
        <span>用户名与密码登录</span>
        <button type="button" class="ys-login-help" @click="error = ''; notice = '请联系管理员获取一次性临时密码，登录后设置新密码。'">忘记密码？</button>
      </div>
      <button class="ys-login-submit" type="submit" :disabled="busy">{{ busy ? '提交中…' : registering ? '注册' : '登录' }}</button>
    </form>
    <p class="ys-login-bottom">
      <template v-if="registering">已有账号？<RouterLink :to="{ path: '/login', query }">立即登录</RouterLink></template>
      <template v-else>还没有账号？<RouterLink :to="{ path: '/register', query }">学员注册</RouterLink><br><RouterLink to="/home">先去看看学习内容 →</RouterLink></template>
    </p>
  </AuthLayout>
</template>

<style scoped>
.registration :deep(.ys-auth-description) { color: #525d78; text-wrap: balance; }
</style>
