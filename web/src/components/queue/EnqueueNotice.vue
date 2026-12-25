<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed } from 'vue'

import AppIcon from '../common/AppIcon.vue'

import type { EnqueueResult } from '../../api/generated/types.gen'

// What a request to queue folders did: how many it queued, and the folders it skipped
// because each already had a job, whose names are behind a disclosure.
const props = defineProps<{ result: EnqueueResult }>()

const queued = computed(() => {
    const count = props.result.jobs.length
    if (count === 0) {
        return 'Queued no folder'
    }
    return count === 1 ? 'Queued 1 folder' : `Queued ${String(count)} folders`
})
const skipped = computed(() => {
    const count = props.result.skipped.length
    return count === 1 ? '1 was already queued' : `${String(count)} were already queued`
})
</script>

<template>
    <div class="enqueue-notice" role="status" data-test="enqueue-notice">
        <p v-if="result.skipped.length === 0">{{ queued }}.</p>
        <CollapsibleRoot v-else class="names">
            <p>
                {{ queued }};
                <CollapsibleTrigger class="link" data-test="skipped-names"
                    >{{ skipped }}<AppIcon class="group-chevron" name="chevron"
                /></CollapsibleTrigger>
            </p>
            <CollapsibleContent>
                <ul class="plain-list names-list">
                    <li v-for="folder in result.skipped" :key="folder.id">
                        {{ folder.name }}
                    </li>
                </ul>
            </CollapsibleContent>
        </CollapsibleRoot>
    </div>
</template>
