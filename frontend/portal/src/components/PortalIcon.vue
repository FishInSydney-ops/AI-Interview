<script setup lang="ts">
const paths = {
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  next: 'm9 6 6 6-6 6',
  external: 'M6 18 18 6M7 6h11v11',
  close: 'M6 6l12 12M6 18 18 6',
  user: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21a8 7 0 0 1 16 0',
  compass: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0Zm-5-5-7 3-3 7 7-3 3-7Z',
  book: 'M12 6C9 4 6 4 2 5v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14',
  chat: 'M7 18H5a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3h14a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3h-6l-6 4v-4ZM7 10v1m5-3v5m5-3v1',
  dice: 'M6 3h12a3 3 0 0 1 3 3v12a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3ZM7.5 7.5h.2m8.6 0h.2M12 12h.2m-4.7 4.5h.2m8.6 0h.2',
  play: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0Zm-12-4 6 4-6 4V8Z',
  map: 'm2 6 7-3 6 3 7-3v15l-7 3-6-3-7 3V6Zm7-3v15m6-12v15',
  pen: 'm4 16 13-13 4 4L8 20l-5 1 1-5Zm10-10 4 4m-5 11h8',
  check: 'm5 12 4 4L19 6',
  chart: 'M4 19v-7m8 7V4m8 15V9',
  layers: 'm12 3 10 5-10 5L2 8l10-5Zm-10 9 10 5 10-5M2 16l10 5 10-5',
}
defineProps<{ name: keyof typeof paths }>()
</script>

<template>
  <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor"
    stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="paths[name]" />
  </svg>
</template>
