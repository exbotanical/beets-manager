<script setup lang="ts">
import {
    TooltipContent,
    TooltipPortal,
    TooltipProvider,
    TooltipRoot,
    TooltipTrigger,
} from 'reka-ui'
import { onMounted, onUnmounted, ref, useTemplateRef, watch } from 'vue'

// Shows `text` on one line, or on at most two `lines`, cut with an ellipsis where it
// overflows; a cut text shows in full in a tooltip on hover and on focus. A button
// takes the trigger's attributes and listeners; a span is focusable while its text is
// cut.
defineOptions({ inheritAttrs: false })
const props = withDefaults(
    defineProps<{ text: string; as?: 'button' | 'span'; lines?: 1 | 2 }>(),
    { as: 'span', lines: 1 },
)

const DELAY_MS = 300

const open = ref(false)
const overflowing = ref(false)
const box = useTemplateRef<HTMLElement>('box')
let observer: null | ResizeObserver = null

function measure(): boolean {
    const element = box.value
    overflowing.value =
        element !== null &&
        (props.lines === 1
            ? element.scrollWidth > element.clientWidth
            : element.scrollHeight > element.clientHeight)
    return overflowing.value
}

function opened(next: boolean): void {
    open.value = next && measure()
}

// A new text can fit or overflow a box whose size stays the same.
watch(
    () => props.text,
    () => {
        measure()
    },
    { flush: 'post' },
)

onMounted(() => {
    measure()
    if (box.value && typeof ResizeObserver === 'function') {
        observer = new ResizeObserver(() => measure())
        observer.observe(box.value)
    }
})
onUnmounted(() => {
    observer?.disconnect()
})
</script>

<template>
    <TooltipProvider :delay-duration="DELAY_MS">
        <TooltipRoot :open="open" @update:open="opened">
            <TooltipTrigger
                v-bind="$attrs"
                :as="as"
                class="truncated"
                :tabindex="as === 'span' && overflowing ? 0 : undefined"
                ><span ref="box" :class="lines === 1 ? 'truncate' : 'clamp'"
                    ><slot>{{ text }}</slot></span
                ></TooltipTrigger
            >
            <TooltipPortal>
                <TooltipContent class="tooltip" side="top" :side-offset="6">{{
                    text
                }}</TooltipContent>
            </TooltipPortal>
        </TooltipRoot>
    </TooltipProvider>
</template>
