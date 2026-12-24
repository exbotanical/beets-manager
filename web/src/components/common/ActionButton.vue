<script setup lang="ts">
import { useId } from 'vue'

// A button that stays rendered; while it cannot act it is disabled and says why.
withDefaults(
    defineProps<{
        test: string
        enabled: boolean
        reason: string
        primary?: boolean
        shortcut?: string
    }>(),
    { primary: false, shortcut: undefined },
)
const emit = defineEmits<{ act: [] }>()

const reasonId = useId()
</script>

<template>
    <button
        type="button"
        class="btn"
        :class="{ 'btn-primary': primary }"
        :data-test="test"
        :aria-keyshortcuts="shortcut"
        :disabled="!enabled"
        :aria-describedby="enabled ? undefined : reasonId"
        :title="enabled ? undefined : reason"
        @click="emit('act')"
    >
        <slot />
    </button>
    <span v-if="!enabled" :id="reasonId" class="sr-only" :data-test="`${test}-reason`">{{
        reason
    }}</span>
</template>
