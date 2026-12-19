<script setup lang="ts">
import { ref, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { useAccount } from './account'
import AccountMenu from './components/AccountMenu.vue'
import BrandMark from '@yunshu/shared/BrandMark.vue'
import PortalIcon from './components/PortalIcon.vue'
import StudentGuide from './components/StudentGuide.vue'
import { platform, usePlatformBranding } from '@yunshu/shared/platform'
import { footerGroups, primaryLinks } from './navigation'

const route = useRoute()
const account = useAccount()
usePlatformBranding()
const guide = ref<InstanceType<typeof StudentGuide>>()
const adminUrl = import.meta.env.VITE_ADMIN_URL || 'http://127.0.0.1:5174/admin/login'

watchEffect(() => {
  document.title = [route.meta.title, platform.name].filter(Boolean).join(' - ')
})

// 仅在主动登录后的首次首页渲染打开，刷新恢复的会话不会触发。
watchEffect(() => {
  if (!account.guidePending || !account.student || !guide.value || !platform.name) return
  if (route.path !== '/' && route.path !== '/home') return
  account.guidePending = false
  guide.value.open()
}, { flush: 'post' })
</script>

<template>
  <RouterView v-if="route.meta.standalone" :key="route.path" />
  <div v-else-if="route.matched.length" class="portal-shell">
    <a class="skip" href="#content">跳到主要内容</a>
    <header class="site-header">
      <div class="wrap header-inner">
        <RouterLink class="brand" to="/home" :title="platform.name">
          <BrandMark />
          <span>{{ platform.name }}</span>
        </RouterLink>
        <nav aria-label="主导航">
          <RouterLink v-for="link in primaryLinks" :key="link.to" :to="link.to"
            :class="{ active: link.to === '/interview' && route.path.startsWith('/interview/') }">
            {{ link.label }}
          </RouterLink>
        </nav>
        <div class="account-links">
          <button type="button" class="guide-link" @click="guide?.open()">
            <PortalIcon name="compass" />新手引导
          </button>
          <AccountMenu />
        </div>
      </div>
    </header>
    <main id="content" tabindex="-1"><RouterView /></main>
    <footer class="site-footer">
      <div class="wrap">
        <div class="footer-grid">
          <div>
            <RouterLink class="brand" to="/home" :title="platform.name">
              <BrandMark /><span>{{ platform.name }}</span>
            </RouterLink>
            <p v-if="platform.description">{{ platform.description }}</p>
          </div>
          <div v-for="group in footerGroups" :key="group.title" class="footer-group">
            <h3>{{ group.title }}</h3>
            <RouterLink v-for="link in group.links" :key="link.to" :to="link.to">{{ link.label }}</RouterLink>
          </div>
        </div>
        <div class="footer-bottom">
          <span>© {{ new Date().getFullYear() }} {{ platform.name }}</span>
          <a :href="adminUrl" target="_blank" rel="noopener noreferrer">管理后台 <PortalIcon name="external" /></a>
        </div>
      </div>
    </footer>
    <StudentGuide ref="guide" :name="platform.name" />
  </div>
</template>
