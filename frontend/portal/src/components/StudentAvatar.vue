<script setup lang="ts">
import { ref } from 'vue'
import { platform } from '@yunshu/shared/platform'
import { useAccount } from '../account'
const account = useAccount()
const failed = ref<number | null>(null)
</script>

<template>
  <span class="student-avatar" aria-hidden="true">
    <img v-if="platform.avatar_file_id && failed !== platform.avatar_file_id"
      :src="'/api/v1/platform/files/' + platform.avatar_file_id" alt="" @error="failed = platform.avatar_file_id">
    <template v-else>{{ Array.from(account.displayName)[0]?.toUpperCase() }}</template>
  </span>
</template>

<style scoped>
.student-avatar { display: inline-grid; place-items: center; width: 2.3em; height: 2.3em; flex: none; overflow: hidden; border-radius: 50%; background: var(--accent); color: #fff; font-weight: 600; }
img { width: 100%; height: 100%; object-fit: cover; }
</style>
