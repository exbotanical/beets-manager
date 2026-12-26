<script setup lang="ts">
import CandidateText from './CandidateText.vue'

import type { CandidateView } from '../../api/generated/types.gen'
import type { MatchFact } from './match'

// The release's best candidate as `fact` shows it, and its other candidates. While
// the release is `usable`, each candidate that would change the match offers to
// match the release against it, at any similarity; `busy` disables the offers.
defineProps<{
    match: CandidateView | null
    fact: MatchFact | null
    others: CandidateView[]
    usable: boolean
    busy: boolean
}>()
const emit = defineEmits<{ use: [releaseId: string] }>()
</script>

<template>
    <div v-if="match && fact" class="fact fact-wide" data-test="match">
        <dt>{{ fact.label }}</dt>
        <dd>
            <CandidateText
                :candidate="match"
                :usable="usable && fact.usable"
                :busy="busy"
                @use="releaseId => emit('use', releaseId)"
            />
            <span v-if="fact.note" class="count-tag match-note" data-test="match-note">{{
                fact.note
            }}</span>
        </dd>
    </div>
    <div v-if="others.length > 0" class="fact fact-wide" data-test="others">
        <dt>Other candidates</dt>
        <dd>
            <ul class="plain-list">
                <li v-for="other in others" :key="`${other.source} ${other.release_id}`">
                    <CandidateText
                        :candidate="other"
                        :usable="usable"
                        :busy="busy"
                        @use="releaseId => emit('use', releaseId)"
                    />
                </li>
            </ul>
        </dd>
    </div>
</template>
