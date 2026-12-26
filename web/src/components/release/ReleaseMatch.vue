<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed, ref, useId } from 'vue'

import AppIcon from '../common/AppIcon.vue'

import CandidateFacts from './CandidateFacts.vue'
import IdentifyForm from './IdentifyForm.vue'
import ManualReleaseForm from './ManualReleaseForm.vue'
import { matchActions, matchFact } from './match'

import type { ReleaseView } from '../../api/generated/types.gen'

// The match of a job's release: its best candidate, the others, and, while the
// release is `editable`, the ways to match it again. A match that stops the release
// opens the ID form; any other sits behind "Match another release". A check that
// blocks the match leaves nothing to match. `notice` says what the last match did.
const props = defineProps<{
    job: string
    release: ReleaseView
    editable: boolean
    busy: boolean
    sources: string
    manual: boolean
    notice: null | string
    identify: (answer: string) => Promise<boolean>
}>()

const NO_MANUAL = 'beets did not load the manual source, so no release can be described.'

const describing = ref(false)
const reasonId = useId()
const fact = computed(() => matchFact(props.release))
const actions = computed(() => matchActions(props.release))
const offered = computed(() => props.editable && actions.value.matchable)

function use(releaseId: string): void {
    void props.identify(releaseId)
}
</script>

<template>
    <dl
        v-if="release.match !== null || release.others.length > 0"
        class="facts"
        data-test="candidates"
    >
        <CandidateFacts
            :match="release.match"
            :fact="fact"
            :others="release.others"
            :usable="offered"
            :busy="busy"
            @use="use"
        />
    </dl>
    <p v-if="notice" class="match-notice" role="status" data-test="match-notice">
        {{ notice }}
    </p>
    <template v-if="offered">
        <template v-if="actions.open">
            <IdentifyForm :sources="sources" :busy="busy" :identify="identify" />
            <CollapsibleRoot v-model:open="describing" :disabled="!manual">
                <div class="detail-actions">
                    <CollapsibleTrigger
                        class="btn"
                        data-test="describe"
                        :title="manual ? undefined : NO_MANUAL"
                        :aria-describedby="manual ? undefined : reasonId"
                        >Describe by hand</CollapsibleTrigger
                    >
                    <span v-if="!manual" :id="reasonId" class="sr-only">{{
                        NO_MANUAL
                    }}</span>
                </div>
                <CollapsibleContent>
                    <ManualReleaseForm :job="job" @done="describing = false" />
                </CollapsibleContent>
            </CollapsibleRoot>
        </template>
        <CollapsibleRoot v-else class="changes">
            <CollapsibleTrigger class="btn btn-quiet" data-test="match-another"
                ><span class="group-chevron"><AppIcon name="chevron" /></span>Match
                another release</CollapsibleTrigger
            >
            <CollapsibleContent>
                <IdentifyForm :sources="sources" :busy="busy" :identify="identify" />
            </CollapsibleContent>
        </CollapsibleRoot>
    </template>
</template>
