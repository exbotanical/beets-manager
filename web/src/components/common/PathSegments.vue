<script setup lang="ts">
import type { PathSegmentView } from '../../api/generated/types.gen'

withDefaults(defineProps<{ segments: PathSegmentView[]; note?: null | string }>(), {
    note: null,
})

function waitingFor(segment: PathSegmentView): string {
    const names = segment.waiting_on.join(', ')
    return `waiting for ${names === '' ? 'beets' : names}`
}
</script>

<template>
    <span class="path mono">
        <template v-for="(segment, index) in segments" :key="index">
            <span v-if="index > 0" class="separator">/</span>
            <span
                v-if="segment.pending"
                data-test="segment-pending"
                class="pending"
                aria-busy="true"
                :title="waitingFor(segment)"
                >{{ segment.text }}</span
            >
            <span v-else data-test="segment">{{ segment.text }}</span>
        </template>
        <span v-if="note" data-test="segments-note" class="note">{{ note }}</span>
    </span>
</template>

<style scoped>
.pending {
    color: transparent;
    background: linear-gradient(
            90deg,
            var(--text-3) 0 40%,
            var(--text-2) 50%,
            var(--text-3) 60% 100%
        )
        0 0 / 300% 100%;
    background-clip: text;
    animation: shimmer 1.4s linear infinite;
}

.note {
    margin-left: 0.5rem;
    font-size: 0.9em;
}

@media (prefers-reduced-motion: reduce) {
    .pending {
        animation: none;
        background: none;
        color: var(--text-3);
    }
}
</style>
