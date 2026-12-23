<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import PortalIcon from './components/PortalIcon.vue'

const route = useRoute()
const title = computed(() => {
  if (route.path === '/practice') {
    if (route.query.mode === 'random') return '随机练习 10 题'
    if (route.query.continue === 'true') return '继续上次学习'
  }
  return route.meta.title
})
</script>

<template>
  <section class="placeholder wrap">
    <PortalIcon :name="route.meta.missing ? 'compass' : 'layers'" />
    <h1>{{ title }}</h1>
    <p>{{ route.meta.missing ? '请检查访问地址，或返回首页。' : '该功能即将开放，敬请期待。' }}</p>
    <RouterLink class="button primary" to="/home">返回首页 <PortalIcon name="arrow" /></RouterLink>
  </section>
</template>

<style scoped>
.placeholder {
  min-height: 46vh;
  margin-block: 48px;
  display: grid;
  place-items: center;
  align-content: center;
  gap: 14px;
  padding: 56px 24px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
}
.placeholder > svg { font-size: 38px; color: var(--accent); }
.placeholder h1 { font-size: 24px; margin: 0; color: var(--ink); }
.placeholder p { color: var(--muted); margin: 0 0 8px; font-size: 14px; }
</style>
