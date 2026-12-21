<script setup lang="ts">
import AppIcon from '../common/AppIcon.vue'
import KeyHint from '../common/KeyHint.vue'

// The buttons of a detail that step to the previous and the next row, and close it.
const emit = defineEmits<{ previous: []; next: []; close: [] }>()
</script>

<template>
    <div class="detail-nav">
        <button
            type="button"
            class="btn btn-ghost"
            aria-label="Previous row"
            aria-keyshortcuts="k"
            data-test="previous"
            @click="emit('previous')"
        >
            <AppIcon name="up" /><KeyHint :keys="['k']" />
        </button>
        <button
            type="button"
            class="btn btn-ghost"
            aria-label="Next row"
            aria-keyshortcuts="j"
            data-test="next"
            @click="emit('next')"
        >
            <AppIcon name="chevron" /><KeyHint :keys="['j']" />
        </button>
        <button
            type="button"
            class="btn btn-ghost"
            aria-label="Close detail, Esc"
            aria-keyshortcuts="Escape"
            data-test="close"
            @click="emit('close')"
        >
            <AppIcon name="close" /><KeyHint :keys="['Esc']" />
        </button>
    </div>
</template>
