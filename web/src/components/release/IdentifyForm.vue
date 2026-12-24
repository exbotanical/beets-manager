<script setup lang="ts">
import { ref } from 'vue'

import { ApiError } from '../../api/client'
import { postIdentify } from '../../api/generated/sdk.gen'

// `match` is the release's best candidate, if any.
const props = defineProps<{ job: string; match: null | string; sources: string }>()

const answer = ref('')
const refused = ref<null | string>(null)

async function identify(): Promise<void> {
    refused.value = null
    try {
        await postIdentify({
            path: { job: props.job },
            body: { answer: answer.value },
            throwOnError: true,
        })
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error.message
    }
}
</script>

<template>
    <form class="field identify" @submit.prevent="identify">
        <dl v-if="match" class="facts">
            <div class="fact fact-wide">
                <dt>Best candidate</dt>
                <dd>{{ match }}</dd>
            </div>
        </dl>
        <label class="form-row">
            <span class="field-label">{{ sources }} release ID or URL</span>
            <input v-model="answer" class="input" type="text" required />
        </label>
        <div class="detail-actions form-actions">
            <button type="submit" class="btn btn-primary">Identify</button>
        </div>
        <p v-if="refused" class="error">{{ refused }}</p>
    </form>
</template>
