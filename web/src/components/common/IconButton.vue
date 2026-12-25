<script setup lang="ts">
import {
    TooltipContent,
    TooltipPortal,
    TooltipProvider,
    TooltipRoot,
    TooltipTrigger,
} from 'reka-ui'
import { useId } from 'vue'

import AppIcon from './AppIcon.vue'
import KeyHint from './KeyHint.vue'

import type { IconName } from './AppIcon.vue'

// A button that shows only its icon. Its `label` names it for assistive technology
// and shows in a tooltip on hover and on focus, with the `keys` of its shortcut.
// It stays rendered; while it cannot act it is disabled and says why.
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
    }>(),
    { enabled: true, reason: '', shortcut: undefined, keys: () => [], quiet: false },
)
const emit = defineEmits<{ act: [] }>()

const DELAY_MS = 300
const reasonId = useId()
</script>

<template>
    <TooltipProvider :delay-duration="DELAY_MS">
        <TooltipRoot>
            <TooltipTrigger as-child>
                <button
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
                </button>
            </TooltipTrigger>
            <TooltipPortal>
                <TooltipContent class="tooltip" side="top" :side-offset="6"
                    >{{ label }}<KeyHint v-if="keys.length > 0" :keys="keys"
                /></TooltipContent>
            </TooltipPortal>
        </TooltipRoot>
    </TooltipProvider>
    <span v-if="!enabled" :id="reasonId" class="sr-only" :data-test="`${test}-reason`">{{
        reason
    }}</span>
</template>
