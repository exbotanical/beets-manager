<script setup lang="ts">
import {
    TooltipContent,
    TooltipPortal,
    TooltipProvider,
    TooltipRoot,
    TooltipTrigger,
} from 'reka-ui'

import KeyHint from './KeyHint.vue'

// Shows `text`, and the `keys` of a shortcut, in a tooltip on hover and on focus of
// its trigger, which the tooltip describes while it is open. The trigger is the one
// element of the slot, such as a button; a `focusable` trigger is a span around the
// slot, which takes the focus. The trigger takes the attributes; a `disabled`
// tooltip shows none.
defineOptions({ inheritAttrs: false })
withDefaults(
    defineProps<{
        text: string
        keys?: string[]
        disabled?: boolean
        focusable?: boolean
    }>(),
    { keys: () => [], disabled: false, focusable: false },
)

const DELAY_MS = 300
</script>

<template>
    <TooltipProvider :delay-duration="DELAY_MS">
        <TooltipRoot :disabled="disabled">
            <TooltipTrigger v-if="focusable" v-bind="$attrs" as="span" tabindex="0"
                ><slot
            /></TooltipTrigger>
            <TooltipTrigger v-else v-bind="$attrs" as-child><slot /></TooltipTrigger>
            <TooltipPortal>
                <TooltipContent class="tooltip" side="top" :side-offset="6"
                    >{{ text }}<KeyHint v-if="keys.length > 0" :keys="keys"
                /></TooltipContent>
            </TooltipPortal>
        </TooltipRoot>
    </TooltipProvider>
</template>
