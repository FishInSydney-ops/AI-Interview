<script setup lang="ts">
import { ref } from 'vue'
import PortalIcon from './PortalIcon.vue'

defineProps<{ name: string }>()
const guide = ref<HTMLDialogElement>()
const steps = [
  { icon: 'map', title: '选择技术方向', text: '在学习路线中找到适合你的起点。' },
  { icon: 'pen', title: '开始刷题练习', text: '按阶段练习，回顾做错的题目。' },
  { icon: 'chat', title: '准备模拟面试', text: '尝试用自己的话讲清思路，再练习应对追问。' },
] as const
defineExpose({ open: () => guide.value?.showModal() })
</script>

<template>
  <dialog ref="guide" aria-labelledby="guide-title">
    <button type="button" class="close" aria-label="关闭引导" @click="guide?.close()"><PortalIcon name="close" /></button>
    <h2 id="guide-title">欢迎来到{{ name }}</h2>
    <ol>
      <li v-for="step in steps" :key="step.icon">
        <PortalIcon :name="step.icon" />
        <div><strong>{{ step.title }}</strong><p>{{ step.text }}</p></div>
      </li>
    </ol>
    <RouterLink class="button primary" to="/routes" @click="guide?.close()">开始学习 <PortalIcon name="arrow" /></RouterLink>
    <button type="button" class="skip-guide" @click="guide?.close()">跳过引导</button>
  </dialog>
</template>

<style scoped>
dialog { width: min(440px, 93%); border: 1px solid var(--line); border-radius: var(--radius); padding: 30px 26px 22px; color: var(--ink); box-shadow: 0 14px 36px #0f172a26; }
dialog::backdrop { background: #0f172a70; }
.close { position: absolute; right: 10px; top: 10px; padding: 6px; font-size: 19px; color: var(--muted); border-radius: var(--radius-sm); }
.close:hover { background: var(--surface-subtle); color: var(--ink); }
h2 { font-size: 20px; text-align: left; overflow-wrap: anywhere; margin: 0; padding-bottom: 14px; border-bottom: 1px solid var(--line-soft); }
ol { display: grid; gap: 16px; margin: 22px 0; padding: 0; list-style: none; }
li { display: flex; gap: 14px; align-items: flex-start; padding: 12px; border: 1px solid var(--line-soft); border-radius: var(--radius); background: var(--surface-subtle); }
li svg { padding: 9px; background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-border); width: 38px; height: 38px; border-radius: var(--radius); flex: none; }
strong { font-size: 14px; }
p { font-size: 13px; margin: 4px 0 0; color: var(--muted); line-height: 1.55; }
.button, .skip-guide { width: 100%; }
.skip-guide { margin-top: 12px; color: var(--muted); font-size: 13px; padding: 6px; }
.skip-guide:hover { color: var(--ink); }
</style>
