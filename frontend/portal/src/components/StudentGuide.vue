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
dialog { width: min(430px, 93%); border: 0; border-radius: 24px; padding: 36px 30px 24px; color: var(--ink); }
dialog::backdrop { background: #18183973; backdrop-filter: blur(4px); }
.close { position: absolute; right: 12px; top: 12px; padding: 6px; font-size: 21px; }
h2 { font-size: 23px; text-align: center; overflow-wrap: anywhere; margin: 0; }
ol { display: grid; gap: 24px; margin: 30px 0; padding: 0; }
li { display: flex; gap: 16px; align-items: center; }
li svg { padding: 11px; background: #f1efff; color: var(--accent); width: 46px; height: 46px; border-radius: 14px; flex: none; }
p { font-size: 14px; margin: 4px 0 0; color: var(--muted); }
.button, .skip-guide { width: 100%; }
.skip-guide { margin-top: 16px; color: var(--muted); }
</style>
