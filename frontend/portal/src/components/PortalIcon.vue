<script setup lang="ts">
const paths = {
  clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2',
  chip: 'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  bot: 'M5 7h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2ZM12 7V3H9m-1 9v2m8-2v2M1 12v3m22-3v3',
  spark: 'M10 3c1 7 2 8 8 9-6 1-7 2-8 9-1-7-2-8-8-9 6-1 7-2 8-9Zm9-1v6m-3-3h6m-3 12v4m-2-2h4',
  test: 'M9 3h6m-5 0v6L4 19q-1 2 2 2h12q3 0 2-2L14 9V3M8 13h8',
  cloud: 'M7 19a5 5 0 1 1 0-10 6 6 0 0 1 12 2 4 4 0 0 1-1 8Z',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
  next: 'm9 6 6 6-6 6',
  external: 'M6 18 18 6M7 6h11v11',
  close: 'M6 6l12 12M6 18 18 6',
  logout: 'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5',
  lock: 'M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2Zm1 0V7a5 5 0 1 1 10 0v3m-5 4v3',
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
  download: 'M12 3v12m0 0-4-4m4 4 4-4M4 19h16',
  history: 'M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5m4-1v5l3 2',
  refresh: 'M20 11a8 8 0 1 0-2 5.3M20 4v7h-7',
  mic: 'M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3Zm-7 9a7 7 0 0 0 14 0m-7 7v3',
  volume: 'M11 5 6 9H3v6h3l5 4V5Zm4 4a4 4 0 0 1 0 6m2.8-8.8a8 8 0 0 1 0 11.6',
  mute: 'M11 5 6 9H3v6h3l5 4V5Zm6 5 5 5m0-5-5 5',
  send: 'm22 2-7 20-4-9-9-4 20-7Z',
}
defineProps<{ name: keyof typeof paths }>()
</script>

<template>
  <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor"
    stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="paths[name]" />
  </svg>
</template>
