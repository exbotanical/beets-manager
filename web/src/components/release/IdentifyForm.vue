<script setup lang="ts">
import { ref } from 'vue'

import { BUSY } from './busy'

// Matches the job's release against the release that an ID or URL of `sources` names.
// `identify` sends the answer and returns whether the server took it, which empties
// the field; `busy` disables the form while a change of the release is sent.
const props = defineProps<{
    sources: string
    busy: boolean
    identify: (answer: string) => Promise<boolean>
}>()

const answer = ref('')

function submit(): Promise<void> {
    return props.identify(answer.value).then(clear)
}

function clear(taken: boolean): void {
    if (taken) {
        answer.value = ''
    }
}
</script>

<template>
    <form class="field identify" data-test="identify-form" @submit.prevent="submit">
        <label class="form-row">
            <span class="field-label">{{ sources }} release ID or URL</span>
            <input v-model="answer" class="input" type="text" required />
        </label>
        <div class="detail-actions form-actions">
            <button
                type="submit"
                class="btn btn-primary"
                :disabled="busy"
                :title="busy ? BUSY : undefined"
            >
                Identify
            </button>
        </div>
    </form>
</template>
