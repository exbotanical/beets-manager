<script setup lang="ts">
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'

import { ApiError } from '../api/client'
import { postRuns } from '../api/generated/sdk.gen'
import SidePane from '../components/common/SidePane.vue'
import FolderCard from '../components/release/FolderCard.vue'
import ReleaseCard from '../components/release/ReleaseCard.vue'
import BulkActions from '../components/run/BulkActions.vue'
import BulkEditor from '../components/run/BulkEditor.vue'
import RunControls from '../components/run/RunControls.vue'
import RunLog from '../components/run/RunLog.vue'
import { importBlocked } from '../components/table/descriptions'
import FolderTable from '../components/table/FolderTable.vue'
import { notImportable, tableRows } from '../components/table/rows'
import { SHEET_MAX_WIDTH, useMediaQuery } from '../lib/layout/media'
import { useFolders } from '../queries/folders'
import { useRunStore } from '../stores/run'

import type { Phase } from '../api/generated/types.gen'
import type { TableMode } from '../components/table/rows'

const ACTIVE: ReadonlySet<Phase> = new Set(['planning', 'reviewing', 'applying'])

const folders = useFolders()
const store = useRunStore()
const refused = ref<null | string>(null)
const selected = ref<string[]>([])
const opened = ref<null | string>(null)
const table = useTemplateRef('table')
// Below this width the table and the pane do not fit side by side.
const narrow = useMediaQuery(`(max-width: ${String(SHEET_MAX_WIDTH)}px)`)

// The run query answers 404 until a run starts.
const runError = computed(() => {
    const { error } = store
    return error instanceof ApiError && error.status === 404 ? null : error
})
const view = computed(() => store.view ?? null)
const active = computed(() =>
    view.value && ACTIVE.has(view.value.phase) ? view.value : null,
)
const mode = computed<TableMode>(() => {
    if (active.value === null) {
        return 'import'
    }
    return active.value.phase === 'reviewing' ? 'review' : 'locked'
})
const rows = computed(() =>
    tableRows(
        folders.data.value?.rows ?? [],
        active.value,
        store.progress?.releases ?? [],
    ),
)
const openedRow = computed(() => rows.value.find(row => row.id === opened.value))
const openedRelease = computed(() =>
    active.value === null ? null : (openedRow.value?.release ?? null),
)
// The rows that Previous and Next step through: the importable ones, then the others.
const detailed = computed(() => [
    ...rows.value.filter(row => !notImportable(row)),
    ...rows.value.filter(row => notImportable(row)),
])
const chosen = computed(() =>
    (active.value?.releases ?? []).filter(release => selected.value.includes(release.id)),
)
// Two or more selected releases of a review open the bulk editor in the pane.
const editing = computed(() => mode.value === 'review' && chosen.value.length >= 2)
const paneLabel = computed(() => {
    if (editing.value) {
        return 'Bulk editor'
    }
    return openedRelease.value === null ? 'Folder detail' : 'Release detail'
})
const paneOpen = computed(() => editing.value || openedRow.value !== undefined)

watch(
    () => view.value?.phase,
    (phase, before) => {
        if (before !== undefined && ACTIVE.has(before) && !(phase && ACTIVE.has(phase))) {
            void folders.refetch()
        }
    },
)
watch(mode, () => {
    selected.value = []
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

/** Closes the detail, and returns the focus to the name of its row. */
async function close(): Promise<void> {
    const id = opened.value
    opened.value = null
    await nextTick()
    document.querySelector<HTMLElement>(`[data-test="name-${id ?? ''}"]`)?.focus()
}

function step(delta: number): void {
    const ids = detailed.value.map(row => row.id)
    const next = ids[ids.indexOf(opened.value ?? '') + delta]
    if (next !== undefined) {
        opened.value = next
    }
}

async function startRun(ids: string[]): Promise<void> {
    refused.value = null
    try {
        await postRuns({ body: { releases: ids }, throwOnError: true })
        await store.refetch()
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error.message
    }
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
        <div class="panel-body">
            <p v-if="refused" class="error">{{ refused }}.</p>
            <p v-if="runError" class="error">{{ runError.message }}</p>
            <RunControls v-if="view" :view="view" :progress="store.progress" />
        </div>
        <BulkActions
            v-if="active && mode === 'review' && chosen.length > 0"
            :count="chosen.length"
            @select-matching="table?.selectMatching()"
            @clear="selected = []"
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
                    :rows="rows"
                    :mode="mode"
                    :run="active"
                    :loading="folders.data.value === undefined"
                    :opened="openedRow === undefined ? null : opened"
                    @import="startRun"
                    @open="id => (opened = id)"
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
                <BulkEditor v-if="editing && active" :releases="chosen" :run="active" />
                <!-- Each release opens with its own card, so no state carries over. -->
                <ReleaseCard
                    v-else-if="openedRelease && active"
                    :key="openedRelease.id"
                    :release="openedRelease"
                    :run="active"
                    :editable="mode === 'review'"
                    :progress="openedRow?.progress ?? null"
                    @previous="step(-1)"
                    @next="step(1)"
                    @close="close"
                />
                <FolderCard
                    v-else-if="openedRow"
                    :key="openedRow.id"
                    :row="openedRow"
                    :blocked="importBlocked(active)"
                    @import="id => startRun([id])"
                    @previous="step(-1)"
                    @next="step(1)"
                    @close="close"
                />
            </SidePane>
        </div>
        <div v-if="view" class="panel-body">
            <RunLog :lines="store.log" />
        </div>
    </section>
</template>
