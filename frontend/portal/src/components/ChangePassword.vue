<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { changePassword } from '../api'
import { message, sessionEnded, useAccount } from '../account'
import PasswordField from './PasswordField.vue'

const props = defineProps<{ reset?: boolean }>()
const account = useAccount()
const router = useRouter()
const current = ref('')
const password = ref('')
const confirmation = ref('')
const error = ref('')
const success = ref(false)
const busy = ref(false)

async function submit() {
  if (busy.value) return
  success.value = false
  if (Array.from(password.value).length < 8 || !password.value.trim()) return error.value = '请设置 8–128 位密码，不能全为空格。'
  if (password.value !== confirmation.value) return error.value = '两次输入的密码不一致。'
  error.value = ''
  busy.value = true
  try {
    await changePassword(password.value, props.reset ? undefined : current.value)
    current.value = password.value = confirmation.value = ''
    success.value = true
    if (props.reset) {
      account.guidePending = true
      account.notifySessionChange()
      await router.replace('/')
    }
  } catch (cause) {
    if (sessionEnded(cause)) await router.replace('/login')
    else error.value = message(cause)
  } finally {
    busy.value = false
  }
}

async function exit() {
  busy.value = true
  try {
    await account.signOut()
    await router.replace('/login')
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="ys-login-form" @submit.prevent="submit" @input="success = false; error = ''">
    <PasswordField v-if="!reset" id="current-password" v-model="current" current label="原密码"
      placeholder="请输入当前密码" :disabled="busy" />
    <PasswordField id="new-password" v-model="password" label="新密码" placeholder="请输入 8–128 位新密码" :disabled="busy" />
    <PasswordField id="confirm-password" v-model="confirmation" label="确认新密码" placeholder="请再次输入新密码" :disabled="busy" />
    <p v-if="error" role="alert" class="ys-login-error">{{ error }}</p>
    <p v-if="success" role="status" class="ys-login-error ys-login-info">密码已更新，其他设备已退出登录。</p>
    <button class="ys-login-submit" :disabled="busy">{{ busy ? '处理中…' : reset ? '保存并登录' : '确认修改' }}</button>
    <button v-if="reset" type="button" class="ys-login-help" :disabled="busy" @click="exit">退出登录</button>
  </form>
</template>
