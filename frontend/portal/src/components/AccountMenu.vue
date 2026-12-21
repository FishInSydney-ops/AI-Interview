<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message, useAccount } from '../account'
import PortalIcon from './PortalIcon.vue'
import StudentAvatar from './StudentAvatar.vue'

const account = useAccount()
const router = useRouter()
const route = useRoute()
const menu = ref<HTMLDivElement>()
const button = ref<HTMLButtonElement>()
const dialog = ref<HTMLDialogElement>()
const open = ref(false)
const busy = ref(false)
const error = ref('')

function outside(event: Event) {
  if (!menu.value?.contains(event.target as Node)) open.value = false
}
onMounted(() => {
  document.addEventListener('pointerdown', outside)
  document.addEventListener('focusin', outside)
})
onUnmounted(() => {
  document.removeEventListener('pointerdown', outside)
  document.removeEventListener('focusin', outside)
})
watch(() => route.fullPath, () => { open.value = false })

async function signOut() {
  if (busy.value) return
  busy.value = true
  try {
    await account.signOut()
    dialog.value?.close()
    await router.replace('/login')
  } catch (cause) {
    error.value = message(cause)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <RouterLink v-if="!account.student" to="/login" class="button primary"><PortalIcon name="user" />登录</RouterLink>
  <div v-else ref="menu" class="student-menu" @keydown.esc="open = false; button?.focus()">
    <button ref="button" class="trigger" :aria-expanded="open" aria-controls="account-panel"
      :aria-label="account.displayName + '，账号菜单'" @click="open = !open">
      <StudentAvatar /><span class="nickname">{{ account.displayName }}</span><PortalIcon name="next" />
    </button>
    <div v-show="open" id="account-panel">
      <RouterLink to="/profile" @click="open = false"><PortalIcon name="user" />个人中心</RouterLink>
      <RouterLink to="/mistakes" @click="open = false"><PortalIcon name="book" />我的错题</RouterLink>
      <RouterLink to="/interview/history" @click="open = false"><PortalIcon name="history" />面试记录</RouterLink>
      <button @click="open = false; error = ''; dialog?.showModal()"><PortalIcon name="logout" />退出登录</button>
    </div>
    <dialog ref="dialog" aria-labelledby="logout-title" @keydown.esc.stop>
      <h2 id="logout-title">确认退出登录？</h2>
      <p>退出后，需重新登录才能查看个人信息。</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button class="button" :disabled="busy" autofocus @click="dialog?.close()">取消</button>
        <button class="button primary" :disabled="busy" @click="signOut">{{ busy ? '退出中…' : '确认退出' }}</button>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.student-menu { position: relative; font-size: 14px; }
.trigger, #account-panel > * { display: flex; align-items: center; gap: 9px; }
.trigger { font-weight: 600; }
.nickname { max-width: 6em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.trigger svg { transform: rotate(90deg); color: var(--muted); }
#account-panel { position: absolute; right: 0; top: calc(100% + 12px); background: white; width: 166px; border: 1px solid var(--line); box-shadow: 0 14px 42px #25265920; padding: 6px; border-radius: 14px; }
#account-panel > * { padding: 12px; width: 100%; border-radius: 9px; }
#account-panel > *:hover { background: #f4f4ff; color: var(--accent); }
#account-panel svg { font-size: 18px; }
dialog { width: min(380px, 90vw); padding: 26px; border: none; border-radius: 18px; color: var(--ink); }
dialog::backdrop { background: #11153766; }
h2 { font-size: 19px; margin: 0; }
p { color: var(--muted); }
[role=alert] { color: #b94242; }
.actions { margin-top: 24px; display: flex; justify-content: flex-end; gap: 8px; }
@media(max-width: 1050px) { .nickname { display: none; } }
</style>
