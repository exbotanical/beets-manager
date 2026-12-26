<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '../api/client'
import { postImport } from '../api/generated/sdk.gen'
import ActionButton from '../components/common/ActionButton.vue'
import NameLabel from '../components/common/NameLabel.vue'
import RequestError from '../components/common/RequestError.vue'
import { replacedName } from '../components/release/outcomes'
import { STATE_LABELS } from '../components/table/rows'
import { useJobDetails } from '../queries/jobs'
import { useQueueStore } from '../stores/queue'

import type { ComponentView, JobDetail } from '../api/generated/types.gen'

// The review of the jobs that the home view selected, which `?jobs=` names; Import
// queues the ready ones for import and changes no other job.
const store = useQueueStore()
const route = useRoute()
const router = useRouter()
const refused = ref<ApiError | null>(null)
// Whether the import is sent; a second press sends nothing.
const sending = ref(false)

const named = computed(() => {
    const { jobs } = route.query
    return new Set(typeof jobs === 'string' && jobs !== '' ? jobs.split(',') : [])
})
const selected = computed(() =>
    (store.view?.jobs ?? []).filter(job => named.value.has(job.id)),
)
const ready = computed(() => selected.value.filter(job => job.state === 'ready'))
const unready = computed(() => selected.value.filter(job => job.state !== 'ready'))
// The releases of the ready jobs, which the review shows in full.
const details = useJobDetails(() => ready.value)
const count = computed(() =>
    ready.value.length === 1 ? '1 release' : `${String(ready.value.length)} releases`,
)

function overrides(job: JobDetail): ComponentView[] {
    return job.release.components.filter(component => component.overridden)
}

function submit(): Promise<void> {
    if (sending.value) {
        return Promise.resolve()
    }
    sending.value = true
    refused.value = null
    return postImport({
        body: { jobs: ready.value.map(job => job.id) },
        throwOnError: true,
    }).then(imported, refusedImport)
}

async function imported(): Promise<void> {
    await router.push('/')
    sending.value = false
}

function refusedImport(error: unknown): void {
    sending.value = false
    if (!(error instanceof ApiError)) {
        throw error
    }
    refused.value = error
}
</script>

<template>
    <section class="panel">
        <div class="panel-head">
            <h1 class="panel-title">Review</h1>
            <p v-if="store.view" class="panel-meta">
                {{ ready.length }} to import, {{ unready.length }} not ready
            </p>
        </div>
        <div class="panel-body">
            <p
                v-if="!store.view || (ready.length > 0 && !details.data.value)"
                class="review-empty"
                aria-busy="true"
            >
                <span class="skeleton" />
            </p>
            <p v-else-if="ready.length === 0" class="review-empty">
                No selected release is ready to import.
            </p>
            <ul v-else class="review-list">
                <li
                    v-for="job in details.data.value"
                    :key="job.id"
                    class="review-item"
                    :data-test="`review-${job.release.id}`"
                >
                    <h2 class="review-title">
                        <NameLabel
                            :name="job.release.name"
                            :not-utf8="job.release.not_utf8"
                            :raw-name="job.release.raw_name"
                        />
                    </h2>
                    <dl v-if="job.release.choice" class="facts review-facts">
                        <div class="fact">
                            <dt>Category</dt>
                            <dd>{{ job.release.choice.category || 'None' }}</dd>
                        </div>
                        <div class="fact">
                            <dt>Genres</dt>
                            <dd data-test="review-genres">
                                {{ job.release.choice.genres.join(', ') || 'None' }}
                            </dd>
                        </div>
                        <div
                            v-if="job.release.preview?.replacement"
                            class="fact fact-wide"
                        >
                            <dt>
                                {{
                                    job.release.choice.replace
                                        ? 'Replaces'
                                        : 'Does not replace'
                                }}
                            </dt>
                            <dd>
                                {{ replacedName(job.release.preview.replacement) }} in
                                <code class="mono">{{
                                    job.release.preview.replacement.folder
                                }}</code>
                            </dd>
                        </div>
                        <div v-if="overrides(job).length > 0" class="fact fact-wide">
                            <dt>Overrides</dt>
                            <dd>
                                <ul class="plain-list">
                                    <li
                                        v-for="component in overrides(job)"
                                        :key="component.name"
                                    >
                                        <code>{{ component.name }}</code>
                                        <span v-if="component.justification">{{
                                            component.justification
                                        }}</span>
                                    </li>
                                </ul>
                            </dd>
                        </div>
                    </dl>
                </li>
            </ul>
            <template v-if="unready.length > 0">
                <h2 class="change-title review-skipped-title">
                    Not ready, so not imported
                </h2>
                <ul class="plain-list" data-test="unready">
                    <li v-for="job in unready" :key="job.id">
                        {{ job.name }}: {{ STATE_LABELS[job.state] }}
                    </li>
                </ul>
            </template>
            <RequestError v-if="refused" :error="refused" />
            <div class="form-actions">
                <ActionButton
                    test="import-ready"
                    primary
                    :enabled="ready.length > 0 && !sending"
                    :reason="
                        sending
                            ? 'The import is being sent.'
                            : 'No selected release is ready to import into the library.'
                    "
                    @act="submit"
                >
                    Import {{ count }} into library
                </ActionButton>
                <button type="button" class="btn" @click="router.push('/')">Back</button>
            </div>
        </div>
    </section>
</template>
