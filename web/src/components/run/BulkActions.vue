<script setup lang="ts">
// The bar of a review's selection: its count, Select all matching, and Clear; the
// bulk editor beside the table changes the selected releases.
defineProps<{ count: number }>()
const emit = defineEmits<{ selectMatching: []; clear: [] }>()
</script>

<template>
    <div
        class="bulkbar"
        role="toolbar"
        :aria-label="`Actions for ${count} selected releases`"
        data-test="bulk-actions"
    >
        <p class="bulk-count">
            <span class="num">{{ count }}</span> selected
        </p>
        <div class="bulk-actions">
            <button
                type="button"
                class="btn btn-bulk"
                data-test="bulk-select-matching"
                @click="emit('selectMatching')"
            >
                Select all matching
            </button>
            <button
                type="button"
                class="btn btn-bulk"
                data-test="bulk-clear"
                @click="emit('clear')"
            >
                Clear
            </button>
        </div>
    </div>
</template>
