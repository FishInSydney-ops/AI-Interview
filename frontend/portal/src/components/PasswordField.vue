<script setup lang="ts">
import { computed, ref } from 'vue'
const props = defineProps<{
  id: string; label: string; placeholder: string; current?: boolean; disabled?: boolean; showStrength?: boolean
}>()
const value = defineModel<string>({ required: true })
const visible = ref(false)
const strength = computed(() => {
  const password = value.value
  if (!props.showStrength || !password) return 0
  if (Array.from(password).length < 8) return 1
  const mixedCase = /[a-z]/.test(password) && /[A-Z]/.test(password)
  const numberAndSymbol = /[0-9]/.test(password) && /[^\p{L}\p{N}\s]/u.test(password)
  return 1 + Number(mixedCase) + Number(numberAndSymbol)
})
</script>

<template>
  <div class="ys-login-field">
    <label :for="id">{{ label }}</label>
    <div class="ys-input-wrap">
      <input :id="id" v-model="value" class="ys-login-input" :type="visible ? 'text' : 'password'"
        :aria-describedby="showStrength ? id + '-strength' : undefined"
        :placeholder="placeholder" :autocomplete="current ? 'current-password' : 'new-password'"
        maxlength="128" :disabled="disabled" required>
      <button class="ys-password-toggle" type="button" :aria-label="(visible ? '隐藏' : '显示') + label"
        :aria-pressed="visible" @click="visible = !visible">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
          <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>
          <path v-if="visible" d="m3 3 18 18"/>
        </svg>
      </button>
    </div>
    <div v-if="showStrength" :id="id + '-strength'" class="strength" :data-level="strength" aria-live="polite">
      <span v-for="index in 3" :key="index" :class="{ filled: index <= strength }" aria-hidden="true"></span>
      <span>密码强度 {{ ['—', '弱', '中', '强'][strength] }}</span>
    </div>
  </div>
</template>

<style scoped>
.strength { display: grid; grid-template-columns: repeat(3, 1fr) auto; align-items: center; gap: 5px; margin-top: 9px; font-size: 12px; color: var(--muted); }
.strength [aria-hidden] { height: 5px; background: #e8ebf4; border-radius: 4px; }
.strength .filled { background: currentColor; }
.strength span:last-child { margin-left: 5px; }
.strength[data-level="1"] { color: #bd4148; }
.strength[data-level="2"] { color: #a35c06; }
.strength[data-level="3"] { color: #087c69; }
</style>
