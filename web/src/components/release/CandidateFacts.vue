<script setup lang="ts">
import CandidateText from './CandidateText.vue'

import type { CandidateView } from '../../api/generated/types.gen'

// The release's best candidate as `label`, and its other candidates; a `usable`
// one offers to match the release against it.
defineProps<{
    match: CandidateView | null
    others: CandidateView[]
    label: string
    usable: boolean
}>()
const emit = defineEmits<{ use: [releaseId: string] }>()
</script>

<template>
    <div v-if="match" class="fact fact-wide" data-test="match">
        <dt>{{ label }}</dt>
        <dd><CandidateText :candidate="match" /></dd>
    </div>
    <div v-if="others.length > 0" class="fact fact-wide" data-test="others">
        <dt>Other candidates</dt>
        <dd>
            <ul class="plain-list">
                <li v-for="other in others" :key="`${other.source} ${other.release_id}`">
                    <CandidateText
                        :candidate="other"
                        :usable="usable"
                        @use="releaseId => emit('use', releaseId)"
                    />
                </li>
            </ul>
        </dd>
    </div>
</template>
