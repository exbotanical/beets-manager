<script setup lang="ts">
import type { Part } from './parts'

// Shows the runs of a formatted text: files and IDs in code style, numbers with
// tabular figures, and a badge toned by whether its value meets its bound.
defineProps<{ parts: readonly Part[] }>()
</script>

<template>
    <span class="formatted"
        ><template v-for="(part, index) in parts" :key="index"
            ><code v-if="part.kind === 'code'" class="mono">{{ part.text }}</code
            ><span v-else-if="part.kind === 'num'" class="num">{{ part.text }}</span
            ><span
                v-else-if="part.kind === 'badge'"
                class="count-tag num"
                data-test="badge"
                :data-tone="part.tone === 'good' ? 'ok' : 'danger'"
                >{{ part.text }}</span
            ><template v-else>{{ part.text }}</template></template
        ></span
    >
</template>
