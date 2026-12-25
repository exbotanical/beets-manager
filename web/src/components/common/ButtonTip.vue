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
// the one button in the slot, which stays the tab stop; a `disabled` tip shows none.
withDefaults(defineProps<{ text: string; keys?: string[]; disabled?: boolean }>(), {
    keys: () => [],
    disabled: false,
})

const DELAY_MS = 300
</script>

<template>
    <TooltipProvider :delay-duration="DELAY_MS">
        <TooltipRoot :disabled="disabled">
            <TooltipTrigger as-child><slot /></TooltipTrigger>
            <TooltipPortal>
                <TooltipContent class="tooltip" side="top" :side-offset="6"
                    >{{ text }}<KeyHint v-if="keys.length > 0" :keys="keys"
                /></TooltipContent>
            </TooltipPortal>
        </TooltipRoot>
    </TooltipProvider>
</template>
