<script setup lang="ts">
import { watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { platform, usePlatformBranding } from '@yunshu/shared/platform'

const route = useRoute()
usePlatformBranding()
watchEffect(() => {
  const brand = platform.name ? platform.name + '后台' : '管理后台'
  document.title = [route.meta.title, brand].filter(Boolean).join(' - ')
})
</script>

<template>
  <RouterView v-slot="{ Component }">
    <component :is="Component" v-if="Component" />
    <div v-else class="admin-connecting" role="status">正在连接管理后台…</div>
  </RouterView>
</template>
