<script lang="ts">
const ICONS = {
    'search': 'M7 2.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9Zm3.5 8 3 3',
    'chevron': 'M4.5 6.5 8 10l3.5-3.5',
    'up': 'M4.5 9.5 8 6l3.5 3.5',
    'sort': 'M5 6.5 8 3.5l3 3M5 9.5l3 3 3-3',
    'close': 'M4.5 4.5l7 7m0-7-7 7',
    'plus': 'M8 3.5v9M3.5 8h9',
    'arrow': 'M3 8h10m-3.5-3.5L13 8l-3.5 3.5',
    'arrow-left': 'M13 8H3m3.5-3.5L3 8l3.5 3.5',
    'copy': 'M5.5 5.5h7v7h-7zM3.5 10.5v-7h7',
    'alert': 'M8 2.5 14 13H2L8 2.5Zm0 4v3m0 2v.5',
    'check': 'M3.5 8.5 6.5 11.5 12.5 4.5',
    'dash': 'M4.5 8h7',
    'replay': 'M3.5 8a4.5 4.5 0 1 0 1.4-3.3M3.5 2.5v2.5H6',
}

export type IconName = keyof typeof ICONS
</script>

<script setup lang="ts">
defineProps<{ name: IconName }>()
</script>

<template>
    <svg class="icon" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
        <path :d="ICONS[name]" />
    </svg>
</template>
