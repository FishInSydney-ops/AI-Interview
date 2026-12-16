<script setup lang="ts">
import { fallbackLogo, logoUrl } from '../platform'
</script>

<template>
  <img :key="logoUrl" :src="logoUrl" alt="" class="ys-brand-mark" @error="fallbackLogo">
</template>

<style scoped>
:where(.ys-brand-mark) { width: 36px; height: 36px; flex: none; object-fit: contain; }
</style>
