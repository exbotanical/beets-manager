<script setup lang="ts">
import { useId } from 'vue'

import ButtonTip from './ButtonTip.vue'

// A button that stays rendered; while it cannot act it is disabled and says why.
// The `keys` of its shortcut show in a tooltip on hover and on focus.
withDefaults(
    defineProps<{
        test: string
        enabled: boolean
        reason: string
        primary?: boolean
        shortcut?: string
        keys?: string[]
    }>(),
    { primary: false, shortcut: undefined, keys: () => [] },
)
const emit = defineEmits<{ act: [] }>()

const reasonId = useId()
</script>

<template>
    <ButtonTip text="Shortcut" :keys="keys" :disabled="keys.length === 0">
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
    </ButtonTip>
    <span v-if="!enabled" :id="reasonId" class="sr-only" :data-test="`${test}-reason`">{{
        reason
    }}</span>
</template>
