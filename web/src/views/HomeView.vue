<script setup lang="ts">
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'

import { ApiError } from '../api/client'
import { postCancel, postClear, postQueue } from '../api/generated/sdk.gen'
import RequestError from '../components/common/RequestError.vue'
import SidePane from '../components/common/SidePane.vue'
import BulkActions from '../components/queue/BulkActions.vue'
import BulkEditor from '../components/queue/BulkEditor.vue'
import EnqueueNotice from '../components/queue/EnqueueNotice.vue'
import QueueLog from '../components/queue/QueueLog.vue'
import FolderCard from '../components/release/FolderCard.vue'
import ReleaseCard from '../components/release/ReleaseCard.vue'
import FolderTable from '../components/table/FolderTable.vue'
import { sortedRows } from '../components/table/order'
import {
    ended,
    jobState,
    live,
    notImportable,
    reviewable,
    tableRows,
} from '../components/table/rows'
import { SHEET_MAX_WIDTH, useMediaQuery } from '../lib/layout/media'
import { useFolders } from '../queries/folders'
import { useJobDetails } from '../queries/jobs'
import { useQueueStore } from '../stores/queue'

import type { EnqueueResult, JobSummary } from '../api/generated/types.gen'
import type { SortOrder } from '../components/table/order'
import type { TableRow } from '../components/table/rows'

const folders = useFolders()
const store = useQueueStore()
const router = useRouter()
const refused = ref<ApiError | null>(null)
// What the last request to queue folders queued and skipped.
const enqueued = ref<EnqueueResult | null>(null)
// Whether a command of the queue is sent; the page sends one at a time.
const sending = ref(false)
const selected = ref<string[]>([])
const opened = ref<null | string>(null)
// Whether a detail was opened since the selection last changed; it keeps the pane.
const detailed = ref(false)
const table = useTemplateRef('table')
// Below this width the table and the pane do not fit side by side.
const narrow = useMediaQuery(`(max-width: ${String(SHEET_MAX_WIDTH)}px)`)

const queue = computed(() => store.view)
const rows = computed(() =>
    tableRows(folders.data.value?.rows ?? [], queue.value?.jobs ?? null, store.progress),
)
// An imported release leaves the table; its folder has moved into the library.
const shown = computed(() => rows.value.filter(row => jobState(row) !== 'imported'))
const order = ref<null | SortOrder>(null)
const openedRow = computed(() => rows.value.find(row => row.id === opened.value))
// A live job, or one whose folder is gone, shows its review; else the folder shows.
const openedJob = computed(() => {
    const row = openedRow.value
    return row?.job && (live(row) || row.folderState === null) ? row.job : null
})
// The rows that Previous and Next step through: the importable ones, then the others.
// The rows that Previous and Next step through, in the table's order.
const stepped = computed(() => [
    ...sortedRows(
        shown.value.filter(row => !notImportable(row)),
        order.value,
    ),
    ...sortedRows(
        shown.value.filter(row => notImportable(row)),
        order.value,
    ),
])
const chosen = computed(() => rows.value.filter(row => selected.value.includes(row.id)))
const reviewed = computed(() =>
    chosen.value.filter(row => reviewable(row)).flatMap(row => jobOf(row)),
)
// Two or more selected releases in review open the bulk editor, until a detail opens.
const editing = computed(() => reviewed.value.length >= 2 && !detailed.value)
// The bulk editor changes the releases of the jobs, which it fetches once it opens.
const bulk = useJobDetails(() => (editing.value ? reviewed.value : []))
const paneLabel = computed(() => {
    if (editing.value) {
        return 'Bulk editor'
    }
    return openedJob.value === null ? 'Folder detail' : 'Release detail'
})
const paneOpen = computed(() => editing.value || openedRow.value !== undefined)
const endedJobs = computed(() =>
    rows.value
        .filter(row => ended(row))
        .map(row => row.job?.id ?? '')
        .join(','),
)

watch(selected, () => {
    detailed.value = false
})
// An import moves its folder into the library, so the folders are listed again.
watch(endedJobs, () => {
    void folders.refetch()
})
// A detail that opens takes the focus, on its heading.
watch(
    () => openedRow.value?.id,
    async (id, before) => {
        if (id !== undefined && before === undefined) {
            await nextTick()
            document.querySelector<HTMLElement>('#detail-title')?.focus()
        }
    },
)

function jobOf(row: TableRow): JobSummary[] {
    return row.job === null ? [] : [row.job]
}

function open(id: string): void {
    opened.value = id
    detailed.value = true
}

/** Closes the detail, and returns the focus to the name of its row. */
async function close(): Promise<void> {
    const id = opened.value
    opened.value = null
    await nextTick()
    document.querySelector<HTMLElement>(`[data-test="name-${id ?? ''}"]`)?.focus()
}

function edit(): void {
    opened.value = null
    detailed.value = false
}

function step(delta: number): void {
    const ids = stepped.value.map(row => row.id)
    const next = ids[ids.indexOf(opened.value ?? '') + delta]
    if (next !== undefined) {
        open(next)
    }
}

function sent(request: () => Promise<unknown>): Promise<void> {
    if (sending.value) {
        return Promise.resolve()
    }
    sending.value = true
    return send(request).finally(idle)
}

async function send(request: () => Promise<unknown>): Promise<void> {
    refused.value = null
    enqueued.value = null
    try {
        await request()
        await store.refetch()
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error
    }
}

function idle(): void {
    sending.value = false
}

// `rerun` runs every check of each folder again, whatever is cached.
function enqueue(ids: string[], rerun = false): Promise<void> {
    return sent(async () => {
        const response = await postQueue({
            body: { folders: ids, rerun },
            throwOnError: true,
        })
        enqueued.value = response.data
    })
}

function cancel(cancelled: TableRow[]): Promise<void> {
    const jobs = cancelled.flatMap(row => jobOf(row)).map(job => job.id)
    return sent(() => postCancel({ body: { jobs }, throwOnError: true }))
}

function cancelAll(): Promise<void> {
    return sent(() => postCancel({ body: { all: true }, throwOnError: true }))
}

function clear(): Promise<void> {
    return sent(() => postClear({ body: {}, throwOnError: true }))
}

async function review(chosenRows: TableRow[]): Promise<void> {
    const jobs = chosenRows.flatMap(row => jobOf(row)).map(job => job.id)
    await router.push({ path: '/review', query: { jobs: jobs.join(',') } })
}
</script>

<template>
    <section class="panel folders">
        <div class="panel-head">
            <h1 class="panel-title">Downloads</h1>
            <p v-if="folders.data.value" class="panel-meta">
                <span class="mono">{{ folders.data.value.folder }}</span>
            </p>
        </div>
        <div v-if="refused || enqueued || store.error" class="panel-body">
            <RequestError v-if="refused" :error="refused" />
            <EnqueueNotice v-if="enqueued" :result="enqueued" />
            <p v-if="store.error" class="error">{{ store.error.message }}</p>
        </div>
        <BulkActions
            v-if="chosen.length > 0"
            :count="chosen.length"
            :editable="reviewed.length"
            :editing="editing"
            @select-matching="table?.selectMatching()"
            @clear="selected = []"
            @edit="edit"
        />
        <p v-if="folders.error.value" class="panel-body error">
            {{ folders.error.value.message }}.
            <RouterLink to="/settings">Open Settings</RouterLink>
        </p>
        <div v-else class="workspace" :data-detail="(paneOpen && !narrow) || undefined">
            <div>
                <FolderTable
                    ref="table"
                    v-model:selected="selected"
                    v-model:order="order"
                    :rows="shown"
                    :loading="folders.data.value === undefined"
                    :queue-loaded="queue !== null"
                    :busy="sending"
                    :opened="openedRow === undefined ? null : opened"
                    @import="enqueue"
                    @review="review"
                    @cancel="cancel"
                    @cancel-all="cancelAll"
                    @clear="clear"
                    @open="open"
                    @close="close"
                />
            </div>
            <SidePane
                :open="paneOpen"
                :sheet="narrow"
                :label="paneLabel"
                :test="editing ? 'bulk-editor' : `detail-${opened ?? ''}`"
                @close="editing ? (selected = []) : close()"
            >
                <template v-if="editing">
                    <BulkEditor
                        v-if="queue && bulk.data.value"
                        :jobs="bulk.data.value"
                        :queue="queue"
                    />
                    <div v-else class="settings-loading" aria-busy="true">
                        <span v-for="index in 3" :key="index" class="skeleton" />
                    </div>
                </template>
                <!-- Each job opens with its own card, so no state carries over. -->
                <ReleaseCard
                    v-else-if="openedJob && queue"
                    :key="openedJob.id"
                    :job="openedJob"
                    :queue="queue"
                    :progress="openedRow?.progress ?? null"
                    @previous="step(-1)"
                    @next="step(1)"
                    @close="close"
                />
                <FolderCard
                    v-else-if="openedRow"
                    :key="openedRow.id"
                    :row="openedRow"
                    :sources="queue?.sources ?? ''"
                    @import="(id, rerun) => enqueue([id], rerun)"
                    @previous="step(-1)"
                    @next="step(1)"
                    @close="close"
                />
            </SidePane>
        </div>
        <div v-if="store.log.length > 0" class="panel-body">
            <QueueLog :lines="store.log" />
        </div>
    </section>
</template>
