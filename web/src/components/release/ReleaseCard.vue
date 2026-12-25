<script setup lang="ts">
import { useQueryCache } from '@pinia/colada'
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed, ref, watch } from 'vue'

import { ApiError } from '../../api/client'
import {
    postGenres,
    postIdentify,
    postOverride,
    postRerun,
    putChoice,
} from '../../api/generated/sdk.gen'
import { useFolderDetail } from '../../queries/folders'
import { useJobDetail } from '../../queries/jobs'
import AppIcon from '../common/AppIcon.vue'
import CoverImage from '../common/CoverImage.vue'
import NameLabel from '../common/NameLabel.vue'
import PathSegments from '../common/PathSegments.vue'
import RequestError from '../common/RequestError.vue'
import CategoryPicker from '../pickers/CategoryPicker.vue'
import GenrePicker from '../pickers/GenrePicker.vue'
import { jobRow, REVIEW_STATES } from '../table/rows'
import RowState from '../table/RowState.vue'

import CandidateFacts from './CandidateFacts.vue'
import CheckList from './CheckList.vue'
import DetailNav from './DetailNav.vue'
import FolderFiles from './FolderFiles.vue'
import IdentifyForm from './IdentifyForm.vue'
import ManualReleaseForm from './ManualReleaseForm.vue'
import { replacedName } from './outcomes'
import ReasonList from './ReasonList.vue'
import ReleaseDiff from './ReleaseDiff.vue'

import type { JobProgress } from '../../api/events'
import type { ChoiceView, JobSummary, QueueView } from '../../api/generated/types.gen'

// The detail of a job, whose release it fetches at the revision that the queue lists.
// A job outside its review, which plans, imports, or ended, shows its choice as text.
const props = withDefaults(
    defineProps<{ job: JobSummary; queue: QueueView; progress?: JobProgress | null }>(),
    { progress: null },
)
const emit = defineEmits<{ previous: []; next: []; close: [] }>()

// How the banner of a job's reason reads: a wait warns, an end that imported
// nothing is a failure.
const JOB_TONES: Readonly<Partial<Record<JobSummary['state'], 'danger' | 'warn'>>> = {
    import_queued: 'warn',
    cancelled: 'warn',
    skipped: 'danger',
    error: 'danger',
}

const refused = ref<ApiError | null>(null)
const describing = ref(false)
const queryCache = useQueryCache()

const detail = useJobDetail(() => props.job)
const release = computed(() => detail.data.value?.release ?? null)
const planning = computed(() => props.job.section === 'planning')
const stateRow = computed(() => jobRow(props.job, props.progress))
const editable = computed(() =>
    REVIEW_STATES.has(props.progress?.state ?? props.job.state),
)
const folder = useFolderDetail(() => props.job.folder)
// The choice as this card last set it. It shows until every change has reached the
// server, one at a time and in order, and the release that arrives has that choice.
const chosen = ref<ChoiceView | null>(null)
const choosing = ref(0)
let choices: Promise<void> = Promise.resolve()
const choice = computed(() => chosen.value ?? release.value?.choice ?? null)
watch(
    () => choosing.value === 0 && sameChoice(release.value?.choice ?? null, chosen.value),
    settled => {
        if (settled) {
            chosen.value = null
        }
    },
)

// A change is fetched once it is made; returns whether the server took it.
async function sent(request: () => Promise<unknown>): Promise<boolean> {
    refused.value = null
    try {
        await request()
        await queryCache.invalidateQueries({ key: ['queue'] })
        return true
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error
        return false
    }
}

function override(
    check: string,
    enabled: boolean,
    justification: string,
): Promise<boolean> {
    return sent(() =>
        postOverride({
            path: { job: props.job.id },
            body: { check, enabled, justification },
            throwOnError: true,
        }),
    )
}

function choose(change: Partial<ChoiceView>): Promise<void> {
    const current = choice.value
    if (!current) {
        return Promise.resolve()
    }
    const next = { ...current, ...change }
    chosen.value = next
    choosing.value += 1
    const sending = choices.then(async () => {
        const taken = await sent(() =>
            putChoice({ path: { job: props.job.id }, body: next, throwOnError: true }),
        )
        // A refused change shows the choice that the server has.
        if (!taken) {
            chosen.value = null
        }
    })
    choices = sending.then(settle, settle)
    return sending
}

function settle(): void {
    choosing.value -= 1
}

function sameChoice(stored: ChoiceView | null, shown: ChoiceView | null): boolean {
    return (
        stored !== null &&
        shown !== null &&
        stored.category === shown.category &&
        stored.replace === shown.replace &&
        stored.genres.length === shown.genres.length &&
        stored.genres.every((genre, index) => genre === shown.genres[index])
    )
}

// Matches the release against the candidate `releaseId`, as Identify does.
function identify(releaseId: string): Promise<boolean> {
    return sent(() =>
        postIdentify({
            path: { job: props.job.id },
            body: { answer: releaseId },
            throwOnError: true,
        }),
    )
}

// Plans the release again from its folder, running `checks` again, or every check.
function rerun(checks: string[]): Promise<boolean> {
    return sent(() =>
        postRerun({ path: { job: props.job.id }, body: { checks }, throwOnError: true }),
    )
}

function addGenre(genre: string): Promise<boolean> {
    return sent(() => postGenres({ body: { genre }, throwOnError: true }))
}
</script>

<template>
    <article
        class="panel detail"
        :data-test="`card-${job.folder}`"
        :aria-busy="planning || undefined"
        aria-labelledby="detail-title"
    >
        <header class="detail-head">
            <CoverImage :release="job.folder" size="detail" />
            <div class="detail-heading">
                <p class="eyebrow"><RowState :row="stateRow" /></p>
                <h2 id="detail-title" class="detail-title" tabindex="-1">
                    <span
                        ><NameLabel
                            :name="job.name"
                            :not-utf8="job.not_utf8"
                            :raw-name="job.raw_name"
                    /></span>
                </h2>
                <p v-if="release" class="detail-meta mono">
                    <span class="wrap-anywhere" data-test="detail-path">{{
                        release.path
                    }}</span>
                </p>
            </div>
            <DetailNav
                @previous="emit('previous')"
                @next="emit('next')"
                @close="emit('close')"
            />
        </header>
        <div class="detail-main">
            <div
                v-if="job.reason"
                class="detail-reason"
                data-test="job-reason"
                :data-tone="JOB_TONES[job.state]"
            >
                <ReasonList :reason="job.reason" />
            </div>
            <template v-if="planning">
                <dl class="facts">
                    <div class="fact">
                        <dt>Match</dt>
                        <dd>
                            <span
                                class="skeleton"
                                aria-busy="true"
                                data-test="skeleton"
                            />
                        </dd>
                    </div>
                    <div class="fact">
                        <dt>Category</dt>
                        <dd><span class="skeleton" /></dd>
                    </div>
                    <div class="fact fact-wide">
                        <dt>Destination</dt>
                        <dd><PathSegments :segments="job.destination" /></dd>
                    </div>
                    <div class="fact fact-wide">
                        <dt>Genres</dt>
                        <dd><span class="skeleton" /><span class="skeleton" /></dd>
                    </div>
                </dl>
            </template>
            <div v-else-if="release === null" class="settings-loading" aria-busy="true">
                <span v-for="index in 3" :key="index" class="skeleton" />
            </div>
            <template v-else-if="release.section === 'ready'">
                <dl class="facts">
                    <div class="fact fact-wide">
                        <dt>Destination</dt>
                        <dd data-test="destination">
                            <PathSegments :segments="release.destination" />
                        </dd>
                    </div>
                    <CandidateFacts
                        :match="release.match"
                        :others="release.others"
                        label="Match"
                        :usable="editable"
                        @use="identify"
                    />
                </dl>
                <CollapsibleRoot v-if="editable" class="changes">
                    <CollapsibleTrigger class="btn btn-quiet" data-test="match-another"
                        ><span class="group-chevron"><AppIcon name="chevron" /></span
                        >Match another release</CollapsibleTrigger
                    >
                    <CollapsibleContent>
                        <IdentifyForm :job="job.id" :sources="queue.sources" />
                    </CollapsibleContent>
                </CollapsibleRoot>
                <template v-if="choice">
                    <template v-if="editable">
                        <div class="form-row">
                            <span class="field-label">Category</span>
                            <div class="form-control">
                                <CategoryPicker
                                    :model-value="choice.category"
                                    :options="queue.category_options"
                                    :proposal="release.category"
                                    @update:model-value="category => choose({ category })"
                                />
                            </div>
                        </div>
                        <div class="form-row">
                            <span class="field-label">Genres</span>
                            <div class="form-control">
                                <GenrePicker
                                    :model-value="choice.genres"
                                    :options="queue.genre_options"
                                    :proposals="release.genres"
                                    @update:model-value="genres => choose({ genres })"
                                    @add="addGenre"
                                    @set-category="category => choose({ category })"
                                />
                            </div>
                        </div>
                        <div class="detail-actions form-actions">
                            <label
                                v-if="release.preview?.replacement"
                                class="switch-label"
                            >
                                <input
                                    type="checkbox"
                                    data-test="replace"
                                    :checked="choice.replace"
                                    @change="choose({ replace: !choice.replace })"
                                />
                                Replace {{ replacedName(release.preview.replacement) }}
                            </label>
                        </div>
                    </template>
                    <dl v-else class="facts" data-test="choice">
                        <div class="fact">
                            <dt>Category</dt>
                            <dd>{{ choice.category || 'None' }}</dd>
                        </div>
                        <div class="fact fact-wide">
                            <dt>Genres</dt>
                            <dd>{{ choice.genres.join(', ') || 'None' }}</dd>
                        </div>
                        <div v-if="release.preview?.replacement" class="fact fact-wide">
                            <dt>
                                {{ choice.replace ? 'Replaces' : 'Does not replace' }}
                            </dt>
                            <dd>
                                {{ replacedName(release.preview.replacement) }} in
                                <code class="mono">{{
                                    release.preview.replacement.folder
                                }}</code>
                            </dd>
                        </div>
                    </dl>
                </template>
                <CheckList
                    :components="release.components"
                    :editable="editable"
                    @override="override"
                    @rerun="rerun"
                />
                <CollapsibleRoot v-if="release.preview" class="changes">
                    <CollapsibleTrigger class="btn btn-quiet" data-test="show-changes"
                        ><span class="group-chevron"><AppIcon name="chevron" /></span>Show
                        all changes</CollapsibleTrigger
                    >
                    <CollapsibleContent>
                        <ReleaseDiff
                            :preview="release.preview"
                            :replace="choice?.replace ?? false"
                            :shared-with="job.shared_with"
                        />
                    </CollapsibleContent>
                </CollapsibleRoot>
            </template>
            <template v-else>
                <div
                    v-if="release.reason && !job.reason"
                    class="detail-reason"
                    data-test="reason"
                    :data-tone="release.section === 'unidentified' ? 'warn' : 'danger'"
                >
                    <ReasonList :reason="release.reason" />
                </div>
                <dl class="facts">
                    <CandidateFacts
                        :match="release.match"
                        :others="release.others"
                        label="Best candidate"
                        :usable="editable"
                        @use="identify"
                    />
                </dl>
                <template v-if="editable">
                    <IdentifyForm :job="job.id" :sources="queue.sources" />
                    <CollapsibleRoot
                        v-if="release.section === 'unidentified'"
                        v-model:open="describing"
                        :disabled="!queue.manual"
                    >
                        <div class="detail-actions">
                            <CollapsibleTrigger class="btn"
                                >Describe by hand</CollapsibleTrigger
                            >
                        </div>
                        <CollapsibleContent>
                            <ManualReleaseForm :job="job.id" @done="describing = false" />
                        </CollapsibleContent>
                    </CollapsibleRoot>
                </template>
                <CheckList
                    :components="release.components"
                    :editable="editable"
                    @override="override"
                    @rerun="rerun"
                />
            </template>
            <RequestError v-if="refused" :error="refused" />
            <FolderFiles
                v-if="folder.data.value"
                :files="folder.data.value.files"
                :total-bytes="folder.data.value.total_bytes"
            />
        </div>
    </article>
</template>
