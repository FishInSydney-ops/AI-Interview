import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError } from '@yunshu/shared/api'
import { getProfile, logout, type Student } from './api'

export function message(error: unknown) {
  return error instanceof ApiError ? error.message : '无法连接服务，请稍后重试。'
}

export function sessionEnded(error: unknown) {
  return error instanceof ApiError && ['SESSION_EXPIRED', 'AUTH_REQUIRED'].includes(error.code)
}

export const useAccount = defineStore('student', () => {
  const student = ref<Student>()
  const restricted = ref(false)
  const unavailable = ref(false)
  const displayName = computed(() => student.value?.nickname || student.value?.username || '')
  const registeredName = ref('')
  const guidePending = ref(false)
  let version = 0
  // 只通知其他标签页重新验证，账号数据和凭据不经广播传递。
  const channel = new BroadcastChannel('yszx-student-session')
  channel.onmessage = () => window.location.reload()

  function notifySessionChange() {
    channel.postMessage('changed')
  }

  function setStudent(value?: Student) {
    version++
    student.value = value
    restricted.value = unavailable.value = false
  }

  async function refresh() {
    const request = ++version
    try {
      const result = await getProfile()
      if (request === version) setStudent(result)
    } catch (error) {
      if (request !== version) return
      setStudent()
      restricted.value = error instanceof ApiError && error.code === 'PASSWORD_RESET_REQUIRED'
      unavailable.value = !restricted.value && !sessionEnded(error)
    }
  }

  async function signOut() {
    await logout()
    setStudent()
    guidePending.value = false
    notifySessionChange()
  }

  return { student, displayName, registeredName, guidePending, restricted, unavailable, setStudent, refresh, signOut, notifySessionChange }
})
