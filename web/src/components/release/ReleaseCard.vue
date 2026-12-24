<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed, ref } from 'vue'

import { ApiError } from '../../api/client'
import { postGenres, postOverride, putChoice } from '../../api/generated/sdk.gen'
import { useFolderDetail } from '../../queries/folders'
import AppIcon from '../common/AppIcon.vue'
import CoverImage from '../common/CoverImage.vue'
import NameLabel from '../common/NameLabel.vue'
import PathSegments from '../common/PathSegments.vue'
import TruncatedText from '../common/TruncatedText.vue'
import CategoryPicker from '../pickers/CategoryPicker.vue'
import GenrePicker from '../pickers/GenrePicker.vue'
import { releaseRow } from '../table/rows'
import RowState from '../table/RowState.vue'

import CheckList from './CheckList.vue'
import DetailNav from './DetailNav.vue'
import FolderFiles from './FolderFiles.vue'
import IdentifyForm from './IdentifyForm.vue'
import ManualReleaseForm from './ManualReleaseForm.vue'
import ReleaseDiff from './ReleaseDiff.vue'

import type { ReleaseProgress } from '../../api/events'
import type { ChoiceView, ReleaseView, RunView } from '../../api/generated/types.gen'

// An uneditable card, while the run plans or imports, shows the choice as text.
const props = withDefaults(
    defineProps<{
        release: ReleaseView
        run: RunView
        editable: boolean
        progress?: null | ReleaseProgress
    }>(),
    { progress: null },
)
const emit = defineEmits<{ previous: []; next: []; close: [] }>()

const refused = ref<null | string>(null)
const describing = ref(false)

const planning = computed(() => props.release.section === 'planning')
const stateRow = computed(() => releaseRow(props.release, props.progress))
const folder = useFolderDetail(() => props.release.id)

async function sent(request: () => Promise<unknown>): Promise<void> {
    refused.value = null
    try {
        await request()
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error.message
    }
}

function override(check: string, enabled: boolean, justification: string): Promise<void> {
    return sent(() =>
        postOverride({
            path: { release: props.release.id },
            body: { check, enabled, justification },
            throwOnError: true,
        }),
    )
}

function choose(change: Partial<ChoiceView>): Promise<void> {
    const choice = props.release.choice
    if (!choice) {
        return Promise.resolve()
    }
    return sent(() =>
        putChoice({
            path: { release: props.release.id },
            body: { ...choice, ...change },
            throwOnError: true,
        }),
    )
}

function addGenre(genre: string): Promise<void> {
    return sent(() => postGenres({ body: { genre }, throwOnError: true }))
}
</script>

<template>
    <article
        class="panel detail"
        :data-test="`card-${release.id}`"
        :aria-busy="planning || undefined"
        aria-labelledby="detail-title"
    >
        <header class="detail-head">
            <CoverImage :release="release.id" size="detail" />
            <div class="detail-heading">
                <p class="eyebrow"><RowState :row="stateRow" /></p>
                <h2 id="detail-title" class="detail-title" tabindex="-1">
                    <span
                        ><NameLabel
                            :name="release.name"
                            :not-utf8="release.not_utf8"
                            :raw-name="release.raw_name"
                    /></span>
                </h2>
                <p class="detail-meta mono">
                    <TruncatedText data-test="detail-path" :text="release.path" />
                </p>
            </div>
            <DetailNav
                @previous="emit('previous')"
                @next="emit('next')"
                @close="emit('close')"
            />
        </header>
        <div class="detail-main">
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
                        <dd><PathSegments :segments="release.destination" /></dd>
                    </div>
                    <div class="fact fact-wide">
                        <dt>Genres</dt>
                        <dd><span class="skeleton" /><span class="skeleton" /></dd>
                    </div>
                </dl>
            </template>
            <template v-else-if="release.section === 'ready'">
                <dl class="facts">
                    <div v-if="release.match" class="fact fact-wide">
                        <dt>Match</dt>
                        <dd>{{ release.match }}</dd>
                    </div>
                    <div class="fact fact-wide">
                        <dt>Destination</dt>
                        <dd data-test="destination">
                            <PathSegments :segments="release.destination" />
                        </dd>
                    </div>
                    <div v-if="release.others.length > 0" class="fact fact-wide">
                        <dt>Other candidates</dt>
                        <dd>
                            <ul class="plain-list">
                                <li v-for="other in release.others" :key="other">
                                    {{ other }}
                                </li>
                            </ul>
                        </dd>
                    </div>
                </dl>
                <template v-if="release.choice">
                    <template v-if="editable">
                        <div class="form-row">
                            <span class="field-label">Category</span>
                            <div class="form-control">
                                <CategoryPicker
                                    :model-value="release.choice.category"
                                    :options="run.category_options"
                                    :proposal="release.category"
                                    @update:model-value="category => choose({ category })"
                                />
                            </div>
                        </div>
                        <div class="form-row">
                            <span class="field-label">Genres</span>
                            <div class="form-control">
                                <GenrePicker
                                    :model-value="release.choice.genres"
                                    :options="run.genre_options"
                                    :proposals="release.genres"
                                    @update:model-value="genres => choose({ genres })"
                                    @add="addGenre"
                                    @set-category="category => choose({ category })"
                                />
                            </div>
                        </div>
                        <div class="detail-actions form-actions">
                            <label class="switch-label">
                                <input
                                    type="checkbox"
                                    data-test="include"
                                    :checked="release.choice.include"
                                    @change="choose({ include: !release.choice.include })"
                                />
                                Import this release
                            </label>
                            <label
                                v-if="release.preview?.replacement"
                                class="switch-label"
                            >
                                <input
                                    type="checkbox"
                                    data-test="replace"
                                    :checked="release.choice.replace"
                                    @change="choose({ replace: !release.choice.replace })"
                                />
                                Replace {{ release.preview.replacement.album }}
                            </label>
                        </div>
                    </template>
                    <dl v-else class="facts" data-test="choice">
                        <div class="fact">
                            <dt>Import</dt>
                            <dd>
                                {{
                                    release.choice.include
                                        ? 'Included'
                                        : 'Skipped in the review'
                                }}
                            </dd>
                        </div>
                        <div class="fact">
                            <dt>Category</dt>
                            <dd>{{ release.choice.category || 'None' }}</dd>
                        </div>
                        <div class="fact fact-wide">
                            <dt>Genres</dt>
                            <dd>{{ release.choice.genres.join(', ') || 'None' }}</dd>
                        </div>
                        <div v-if="release.preview?.replacement" class="fact fact-wide">
                            <dt>
                                {{
                                    release.choice.replace
                                        ? 'Replaces'
                                        : 'Does not replace'
                                }}
                            </dt>
                            <dd>{{ release.preview.replacement.album }}</dd>
                        </div>
                    </dl>
                </template>
                <CheckList
                    :components="release.components"
                    :editable="editable"
                    @override="override"
                />
                <CollapsibleRoot v-if="release.preview" class="changes">
                    <CollapsibleTrigger class="btn btn-quiet" data-test="show-changes"
                        ><span class="group-chevron"><AppIcon name="chevron" /></span>Show
                        all changes</CollapsibleTrigger
                    >
                    <CollapsibleContent>
                        <ReleaseDiff
                            :preview="release.preview"
                            :replace="release.choice?.replace ?? false"
                        />
                    </CollapsibleContent>
                </CollapsibleRoot>
            </template>
            <template v-else>
                <p
                    v-if="release.reason"
                    class="detail-reason"
                    data-test="reason"
                    :data-tone="release.section === 'unidentified' ? 'warn' : 'danger'"
                >
                    <AppIcon name="alert" />{{ release.reason }}
                </p>
                <template v-if="release.section === 'unidentified' && editable">
                    <IdentifyForm :release="release" :sources="run.sources" />
                    <div class="detail-actions">
                        <button
                            type="button"
                            class="btn"
                            :disabled="!run.manual"
                            @click="describing = !describing"
                        >
                            Describe by hand
                        </button>
                    </div>
                    <ManualReleaseForm
                        v-if="describing"
                        :release="release.id"
                        @done="describing = false"
                    />
                </template>
                <CheckList
                    :components="release.components"
                    :editable="editable"
                    @override="override"
                />
            </template>
            <p v-if="refused" class="error">{{ refused }}</p>
            <FolderFiles
                v-if="folder.data.value"
                :files="folder.data.value.files"
                :total-bytes="folder.data.value.total_bytes"
            />
        </div>
    </article>
</template>
