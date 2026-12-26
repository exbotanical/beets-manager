<script setup lang="ts">
import { computed } from 'vue'

import { useFolderDetail } from '../../queries/folders'
import ActionButton from '../common/ActionButton.vue'
import CoverImage from '../common/CoverImage.vue'
import IconButton from '../common/IconButton.vue'
import NameLabel from '../common/NameLabel.vue'
import { importable } from '../table/rows'
import RowState from '../table/RowState.vue'

import CandidateText from './CandidateText.vue'
import CheckList from './CheckList.vue'
import DetailNav from './DetailNav.vue'
import FolderFiles from './FolderFiles.vue'
import QueueByIdForm from './QueueByIdForm.vue'
import ReasonList from './ReasonList.vue'

import type { TableRow } from '../table/rows'

// The detail of a folder without a live job: its state, its cached checks, its
// cached match, and its files; an importable folder offers to queue its job, and to
// queue it with every check run again, `rerun`, whatever is cached.
const props = defineProps<{ row: TableRow; sources: string }>()
const emit = defineEmits<{
    import: [id: string, rerun: boolean]
    previous: []
    next: []
    close: []
}>()

const folder = useFolderDetail(() => props.row.id)
const detail = computed(() => folder.data.value ?? null)
const offered = computed(() => importable(props.row))
const refusal = computed(() =>
    props.row.queueKnown
        ? 'It is not a release that can be queued.'
        : 'The queue is loading; the folder can be queued once it has loaded.',
)
</script>

<template>
    <article
        class="panel detail"
        :data-test="`folder-${row.id}`"
        :aria-busy="detail === null || undefined"
        aria-labelledby="detail-title"
    >
        <header class="detail-head">
            <CoverImage :release="row.id" size="detail" />
            <div class="detail-heading">
                <p class="eyebrow"><RowState :row="row" /></p>
                <h2 id="detail-title" class="detail-title" tabindex="-1">
                    <span
                        ><NameLabel
                            :name="row.name"
                            :not-utf8="row.notUtf8"
                            :raw-name="row.rawName"
                    /></span>
                </h2>
                <p v-if="detail" class="detail-meta mono">
                    <span class="wrap-anywhere" data-test="detail-path">{{
                        detail.path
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
            <p v-if="folder.error.value" class="error">
                {{ folder.error.value.message }}
            </p>
            <div v-if="row.reason" class="detail-reason" data-test="folder-reason">
                <ReasonList :reason="row.reason" />
            </div>
            <div class="detail-actions">
                <ActionButton
                    test="import-folder"
                    primary
                    :enabled="offered"
                    :reason="refusal"
                    @act="emit('import', row.id, false)"
                >
                    Queue this folder
                </ActionButton>
                <IconButton
                    test="import-folder-rerun"
                    icon="rerun"
                    label="Queue and re-run all checks"
                    :enabled="offered"
                    :reason="refusal"
                    @act="emit('import', row.id, true)"
                />
            </div>
            <QueueByIdForm
                :folder="row.id"
                :sources="sources"
                :enabled="offered"
                :reason="refusal"
            />
            <template v-if="detail">
                <dl v-if="detail.match" class="facts">
                    <div class="fact fact-wide">
                        <dt>Cached match</dt>
                        <dd><CandidateText :candidate="detail.match.candidate" /></dd>
                    </div>
                    <div v-if="detail.match.destination" class="fact fact-wide">
                        <dt>Destination</dt>
                        <dd class="mono">{{ detail.match.destination }}</dd>
                    </div>
                </dl>
                <CheckList
                    v-if="detail.cached"
                    :components="detail.components"
                    :editable="false"
                />
                <p v-else class="field-source" data-test="no-cached-plan">
                    {{
                        detail.components.length > 0
                            ? 'No check has a cached result yet; queueing the folder runs them.'
                            : 'The folder has no plan.'
                    }}
                </p>
                <FolderFiles :files="detail.files" :total-bytes="detail.total_bytes" />
            </template>
            <div
                v-else-if="!folder.error.value"
                class="settings-loading"
                aria-busy="true"
            >
                <span v-for="index in 3" :key="index" class="skeleton" />
            </div>
        </div>
    </article>
</template>
