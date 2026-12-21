<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { ApiError } from '../../api/client'
import { getManual, postManual } from '../../api/generated/sdk.gen'

const props = defineProps<{ release: string }>()
const emit = defineEmits<{ done: [] }>()

const text = ref('')
const problems = ref<string[]>([])

onMounted(async () => {
    const { data } = await getManual({
        path: { release: props.release },
        throwOnError: true,
    })
    text.value = data.text
})

async function describe(): Promise<void> {
    problems.value = []
    try {
        await postManual({
            path: { release: props.release },
            body: { text: text.value },
            throwOnError: true,
        })
        emit('done')
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        problems.value = error.message.split('\n')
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
                <ul v-if="problems.length > 0" class="error">
                    <li v-for="problem in problems" :key="problem">{{ problem }}</li>
                </ul>
            </div>
        </div>
        <div class="detail-actions form-actions">
            <button type="submit" class="btn btn-primary">Save the description</button>
        </div>
    </form>
</template>
