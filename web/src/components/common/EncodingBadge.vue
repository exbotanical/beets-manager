<script setup lang="ts">
defineProps<{ rawName: null | string }>()
</script>

<template>
    <abbr
        data-test="not-utf8"
        class="badge badge-encoding"
        :title="`bytes: ${rawName ?? ''}`"
        >not UTF-8</abbr
    >
</template>
