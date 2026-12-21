<script setup lang="ts">
defineProps<{ keys: string[] }>()
</script>

<template>
    <span class="keys" aria-hidden="true"
        ><kbd v-for="key in keys" :key="key">{{ key }}</kbd></span
    >
</template>
