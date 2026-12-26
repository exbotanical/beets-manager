<script setup lang="ts">
import { useQueryCache } from '@pinia/colada'
import { ref } from 'vue'

import { ApiError } from '../../api/client'
import { postQueue } from '../../api/generated/sdk.gen'

// Queues the folder `folder`, its match forced to the release that an ID or URL of
// `sources`, the metadata sources, names, as `import --identify` forces it. While it
// is not `enabled`, the form says why: `reason`.
const props = withDefaults(
    defineProps<{ folder: string; sources: string; enabled: boolean; reason?: string }>(),
    { reason: '' },
)

const SKIPPED = 'The folder already has a job in the queue, so it was not queued again.'

const queryCache = useQueryCache()
const answer = ref('')
const refused = ref<null | string>(null)
const sending = ref(false)

async function submit(): Promise<void> {
    refused.value = null
    sending.value = true
    try {
        const { data } = await postQueue({
            body: { folders: [props.folder], release_id: answer.value },
            throwOnError: true,
        })
        refused.value = data.skipped.length > 0 ? SKIPPED : null
        await queryCache.invalidateQueries({ key: ['queue'] })
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error.message
    } finally {
        sending.value = false
    }
}
</script>

<template>
    <form class="field identify" data-test="queue-by-id" @submit.prevent="submit">
        <label class="form-row">
            <span class="field-label">{{ sources }} release ID or URL</span>
            <input
                v-model="answer"
                class="input"
                type="text"
                required
                :disabled="!enabled"
                data-test="queue-by-id-answer"
            />
        </label>
        <div class="detail-actions form-actions">
            <button
                type="submit"
                class="btn"
                data-test="queue-by-id-submit"
                :disabled="!enabled || sending"
                :title="enabled ? undefined : reason"
            >
                Queue with this release ID
            </button>
        </div>
        <p v-if="!enabled && reason" class="field-source" data-test="queue-by-id-reason">
            {{ reason }}
        </p>
        <p v-if="refused" class="error" role="alert">{{ refused }}</p>
    </form>
</template>
