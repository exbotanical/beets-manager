<script setup lang="ts">
import { ToolbarButton } from 'reka-ui'
import { useId } from 'vue'

import AppTooltip from './AppTooltip.vue'

// A button that stays rendered; while it cannot act it is disabled and says why.
// The `keys` of its shortcut show in a tooltip on hover and on focus. In a `toolbar`,
// it is one of the toolbar's buttons, which the arrow keys move between.
withDefaults(
    defineProps<{
        test: string
        enabled: boolean
        reason: string
        primary?: boolean
        shortcut?: string
        keys?: string[]
        toolbar?: boolean
    }>(),
    { primary: false, shortcut: undefined, keys: () => [], toolbar: false },
)
const emit = defineEmits<{ act: [] }>()

const reasonId = useId()
</script>

<template>
    <AppTooltip text="Shortcut" :keys="keys" :disabled="keys.length === 0">
        <component
            :is="toolbar ? ToolbarButton : 'button'"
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
        </component>
    </AppTooltip>
    <span v-if="!enabled" :id="reasonId" class="sr-only" :data-test="`${test}-reason`">{{
        reason
    }}</span>
</template>
