<script setup lang="ts">
defineProps<{ lines: string[] }>()
</script>

<template>
    <pre class="log" tabindex="0">{{ lines.join('\n') }}</pre>
</template>
