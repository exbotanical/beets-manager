<script setup lang="ts">
import { onUnmounted, ref } from 'vue'

import { copyText } from '../../lib/clipboard/copy'

import AppIcon from './AppIcon.vue'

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
        <button
            type="button"
            class="btn btn-quiet btn-compact btn-icon"
            data-test="copy"
            :aria-label="label"
            :title="label"
            @click="copy"
        >
            <AppIcon name="copy" />
        </button>
        <span class="copy-status" role="status">{{
            copied === null ? '' : copied ? 'Copied' : 'Copy failed'
        }}</span>
    </span>
</template>
