<script setup lang="ts">
import { onUnmounted, ref } from 'vue'

import { copyText } from '../../lib/clipboard/copy'

import IconButton from './IconButton.vue'

// `label` names what the button copies, for assistive technology and its tooltip.
const props = defineProps<{ text: string; label: string }>()

// How long "Copied" shows after a copy.
const CONFIRM_MS = 1500

const copied = ref<boolean | null>(null)
let timer: ReturnType<typeof setTimeout> | undefined

async function copy(): Promise<void> {
    copied.value = await copyText(props.text)
    clearTimeout(timer)
    timer = setTimeout(() => {
        copied.value = null
    }, CONFIRM_MS)
}

onUnmounted(() => {
    clearTimeout(timer)
})
</script>

<template>
    <span class="copy">
        <IconButton test="copy" icon="copy" :label="label" quiet @act="copy" />
        <span class="copy-status" role="status">{{
            copied === null ? '' : copied ? 'Copied' : 'Copy failed'
        }}</span>
    </span>
</template>
