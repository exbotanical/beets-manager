<script setup lang="ts">
import TruncatedText from '../common/TruncatedText.vue'

import { byteSize } from './size'

import type { ProgressView } from '../../api/events'

defineProps<{ progress: null | ProgressView }>()
</script>

<template>
    <div v-if="progress && progress.phase" class="readings">
        <div class="reading">
            <span class="reading-label">{{ progress.phase }}</span>
            <span class="reading-value"
                ><span class="num">{{ progress.files_done }}</span> of
                <span class="num">{{ progress.files_total }}</span><span class="unit">{{
                    progress.unit
                }}</span></span
            >
            <progress
                class="meter"
                :max="progress.files_total || 1"
                :value="progress.files_done"
                :aria-label="progress.phase"
            />
            <span class="reading-note"
                >{{ byteSize(progress.bytes_done) }} of
                {{ byteSize(progress.bytes_total) }}</span
            >
            <TruncatedText
                v-if="progress.oldest"
                class="reading-oldest"
                :text="`Oldest in progress: ${progress.oldest} (${Math.round(progress.oldest_age_seconds)} s)`"
            />
        </div>
    </div>
</template>
