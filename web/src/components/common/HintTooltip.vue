<script setup lang="ts">
import {
    TooltipContent,
    TooltipPortal,
    TooltipProvider,
    TooltipRoot,
    TooltipTrigger,
} from 'reka-ui'

// Shows `text` in a tooltip on hover and on keyboard focus of the slot, which the
// tooltip describes while it is open; the trigger takes the attributes.
defineOptions({ inheritAttrs: false })
defineProps<{ text: string }>()

const DELAY_MS = 300
</script>

<template>
    <TooltipProvider :delay-duration="DELAY_MS">
        <TooltipRoot>
            <TooltipTrigger v-bind="$attrs" as="span" tabindex="0"
                ><slot
            /></TooltipTrigger>
            <TooltipPortal>
                <TooltipContent class="tooltip" side="top" :side-offset="6">{{
                    text
                }}</TooltipContent>
            </TooltipPortal>
        </TooltipRoot>
    </TooltipProvider>
</template>
