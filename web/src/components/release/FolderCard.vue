<script setup lang="ts">
import { computed } from 'vue'

import { useFolderDetail } from '../../queries/folders'
import CoverImage from '../common/CoverImage.vue'
import NameLabel from '../common/NameLabel.vue'
import TruncatedText from '../common/TruncatedText.vue'
import { importable } from '../table/rows'
import RowState from '../table/RowState.vue'

import CheckList from './CheckList.vue'
import DetailNav from './DetailNav.vue'
import FolderFiles from './FolderFiles.vue'

import type { TableRow } from '../table/rows'

// The detail of a folder outside a run: its state, its cached checks, its cached
// match, and its files; an importable folder offers its import.
// `blocked` says why no folder can be imported now; null when one can.
const props = defineProps<{ row: TableRow; blocked: null | string }>()
const emit = defineEmits<{ import: [id: string]; previous: []; next: []; close: [] }>()

const folder = useFolderDetail(() => props.row.id)
const detail = computed(() => folder.data.value ?? null)
const offered = computed(() => props.blocked === null && importable(props.row))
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
                    <TruncatedText data-test="detail-path" :text="detail.path" />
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
            <p v-if="row.reason" class="detail-reason" data-test="folder-reason">
                {{ row.reason }}
            </p>
            <div class="detail-actions">
                <button
                    type="button"
                    class="btn btn-primary"
                    data-test="import-folder"
                    :disabled="!offered"
                    :aria-describedby="blocked ? 'folder-import-blocked' : undefined"
                    @click="emit('import', row.id)"
                >
                    Import this folder
                </button>
                <p
                    v-if="blocked"
                    id="folder-import-blocked"
                    class="field-source"
                    data-test="folder-import-blocked"
                >
                    {{ blocked }}
                </p>
            </div>
            <template v-if="detail">
                <dl v-if="detail.match" class="facts">
                    <div class="fact fact-wide">
                        <dt>Cached match</dt>
                        <dd>{{ detail.match.candidate }}</dd>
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
                            ? 'No check has a cached result yet; an import runs them.'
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
