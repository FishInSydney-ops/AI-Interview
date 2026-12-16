import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import defaultLogo from './assets/default-logo.png'
import { apiRequest } from './api'

interface PlatformSettings {
  name: string
  description: string
  logo_file_id: number | null
  avatar_file_id: number | null
}

// Each frontend keeps only the public display settings, never an admin session.
export const platform = reactive<PlatformSettings>({
  name: '',
  description: '',
  logo_file_id: null,
  avatar_file_id: null,
})
const failedLogo = ref<number | null>(null)
export const logoUrl = computed(() => {
  if (!platform.name) return undefined
  const id = platform.logo_file_id
  return id && id !== failedLogo.value ? '/api/v1/platform/files/' + id : defaultLogo
})

export function fallbackLogo(event: Event) {
  const image = event.target as HTMLImageElement
  if (image.getAttribute('src') === logoUrl.value) failedLogo.value = platform.logo_file_id
}

let latest = 0

export async function loadPlatform() {
  const request = ++latest
  try {
    const settings = await apiRequest<PlatformSettings>('/api/v1/platform/settings', { cache: 'no-store' })
    if (request !== latest) return
    if (!settings.name?.trim()) throw new Error('缺少平台名称')
    platform.name = settings.name.trim()
    platform.description = settings.description
    platform.logo_file_id = settings.logo_file_id
    platform.avatar_file_id = settings.avatar_file_id
    failedLogo.value = null
  } catch {
    // A temporary outage must not erase the last successfully loaded name or logo.
    if (request === latest && !platform.name) platform.name = '学习平台'
  }
}

// Install once at each app root. The two apps are served from different origins.
export function usePlatformBranding() {
  let interval: number
  let refreshing = false
  async function refresh() {
    if (document.hidden || refreshing) return
    refreshing = true
    try {
      await loadPlatform()
    } finally {
      refreshing = false
    }
  }
  onMounted(() => {
    void refresh()
    window.addEventListener('focus', refresh)
    window.addEventListener('online', refresh)
    document.addEventListener('visibilitychange', refresh)
    interval = window.setInterval(refresh, 30000)
  })
  onUnmounted(() => {
    window.clearInterval(interval)
    window.removeEventListener('focus', refresh)
    window.removeEventListener('online', refresh)
    document.removeEventListener('visibilitychange', refresh)
  })
  watch(logoUrl, src => {
    const icon = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
    if (icon && src) icon.href = src
  }, { immediate: true })
}
