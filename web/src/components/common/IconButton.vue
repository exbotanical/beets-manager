<script setup lang="ts">
import { ToolbarButton } from 'reka-ui'
import { useId } from 'vue'

import AppIcon from './AppIcon.vue'
import AppTooltip from './AppTooltip.vue'

import type { IconName } from './AppIcon.vue'

// A button that shows only its icon. Its `label` names it for assistive technology
// and shows in a tooltip on hover and on focus, with the `keys` of its shortcut.
// It stays rendered; while it cannot act it is disabled and says why. In a `toolbar`,
// it is one of the toolbar's buttons, which the arrow keys move between.
withDefaults(
    defineProps<{
        test: string
        icon: IconName
        label: string
        enabled?: boolean
        reason?: string
        shortcut?: string
        keys?: string[]
        quiet?: boolean
        toolbar?: boolean
    }>(),
    {
        enabled: true,
        reason: '',
        shortcut: undefined,
        keys: () => [],
        quiet: false,
        toolbar: false,
    },
)
const emit = defineEmits<{ act: [] }>()

const reasonId = useId()
</script>

<template>
    <AppTooltip :text="label" :keys="keys">
        <component
            :is="toolbar ? ToolbarButton : 'button'"
            type="button"
            class="btn btn-icon"
            :class="{ 'btn-quiet': quiet }"
            :data-test="test"
            :aria-label="label"
            :aria-keyshortcuts="shortcut"
            :disabled="!enabled"
            :aria-describedby="enabled ? undefined : reasonId"
            :title="enabled ? undefined : reason"
            @click="emit('act')"
        >
            <AppIcon :name="icon" />
        </component>
    </AppTooltip>
    <span v-if="!enabled" :id="reasonId" class="sr-only" :data-test="`${test}-reason`">{{
        reason
    }}</span>
</template>
