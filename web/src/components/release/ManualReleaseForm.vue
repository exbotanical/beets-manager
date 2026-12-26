<script setup lang="ts">
import { useQueryCache } from '@pinia/colada'
import { onMounted, ref } from 'vue'

import { ApiError } from '../../api/client'
import { getManual, postManual } from '../../api/generated/sdk.gen'

// The release sheet of a job's release, which describes it by hand and matches the
// release against that description. The sheet loads its draft from the server.
const props = defineProps<{ job: string }>()
const emit = defineEmits<{ done: [] }>()

const text = ref('')
const problems = ref<string[]>([])
const sending = ref(false)
const queryCache = useQueryCache()

onMounted(async () => {
    try {
        const { data } = await getManual({
            path: { job: props.job },
            throwOnError: true,
        })
        text.value = data.text
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        problems.value = [error.message]
    }
})

async function describe(): Promise<void> {
    problems.value = []
    sending.value = true
    try {
        await postManual({
            path: { job: props.job },
            body: { text: text.value },
            throwOnError: true,
        })
        await queryCache.invalidateQueries({ key: ['queue'] })
        emit('done')
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        problems.value = error.message.split('\n')
    } finally {
        sending.value = false
    }
}
</script>

<template>
    <form class="field manual" @submit.prevent="describe">
        <div class="form-row">
            <span class="field-label">Release sheet</span>
            <div class="form-control">
                <textarea
                    v-model="text"
                    class="input mono"
                    rows="20"
                    cols="80"
                    aria-label="Release sheet"
                />
                <ul v-if="problems.length > 0" class="error" role="alert">
                    <li v-for="problem in problems" :key="problem">{{ problem }}</li>
                </ul>
            </div>
        </div>
        <div class="detail-actions form-actions">
            <button type="submit" class="btn btn-primary" :disabled="sending">
                Save the description
            </button>
        </div>
    </form>
</template>
