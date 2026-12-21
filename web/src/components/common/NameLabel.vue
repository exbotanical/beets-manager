<script setup lang="ts">
import EncodingBadge from './EncodingBadge.vue'

defineProps<{ name: string; notUtf8: boolean; rawName: null | string }>()
</script>

<template>
    <span class="name">{{ name }}</span>
    <EncodingBadge v-if="notUtf8" :raw-name="rawName" />
</template>
