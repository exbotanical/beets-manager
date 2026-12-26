<script setup lang="ts">
import { useQueryCache } from '@pinia/colada'
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed, ref } from 'vue'

import { ApiError } from '../../api/client'
import { postBatch, postUndo } from '../../api/generated/sdk.gen'
import ActionButton from '../common/ActionButton.vue'
import AppCheckbox from '../common/AppCheckbox.vue'
import AppIcon from '../common/AppIcon.vue'
import RequestError from '../common/RequestError.vue'
import CategoryPicker from '../pickers/CategoryPicker.vue'
import GenrePicker from '../pickers/GenrePicker.vue'

import {
    batchRequest,
    categorySummary,
    checkedOf,
    chosenJobs,
    editedState,
    flagState,
    genreTallies,
    NO_EDITS,
    overrideGroups,
    pendingChanges,
    replaceTally,
    toggledFlag,
    toggleGenre,
} from './bulk'

import type { JobDetail, QueueView } from '../../api/generated/types.gen'
import type { BulkEdits, OverrideGroup } from './bulk'

// Changes every selected job in review at once; Apply sends the edits as one batch,
// which Undo reverts. The other jobs of the queue go on.
const props = defineProps<{ jobs: JobDetail[]; queue: QueueView }>()

const queryCache = useQueryCache()
const edits = ref<BulkEdits>(NO_EDITS)
// The justification of each check's override, until it is sent.
const justifications = ref<Record<string, string>>({})
const refused = ref<ApiError | null>(null)

const chosen = computed(() => chosenJobs(props.jobs))
const category = computed(() => categorySummary(props.jobs))
const genres = computed(() => genreTallies(props.jobs))
const listed = computed(() => new Set(genres.value.map(item => item.value)))
const newGenres = computed(() =>
    edits.value.added.filter(genre => !listed.value.has(genre)),
)
const replace = computed(() => replaceTally(props.jobs))
const groups = computed(() => overrideGroups(props.jobs))
const pending = computed(() => pendingChanges(edits.value, props.jobs))
const categoryPlaceholder = computed(() =>
    category.value.shared === null
        ? `Mixed (${String(category.value.distinct)} categories)`
        : 'Category',
)

function setCategory(value: string): void {
    edits.value = {
        ...edits.value,
        category: value === category.value.shared ? null : value,
    }
}

function setNewGenres(values: string[]): void {
    const kept = edits.value.added.filter(genre => listed.value.has(genre))
    edits.value = { ...edits.value, added: [...kept, ...values] }
}

function justification(group: OverrideGroup): string {
    return justifications.value[group.check] ?? group.suggestion
}

function toggleOverride(group: OverrideGroup): void {
    const { [group.check]: current, ...others } = edits.value.overrides
    edits.value = {
        ...edits.value,
        overrides:
            current === undefined
                ? { ...others, [group.check]: justification(group) }
                : others,
    }
}

function justify(group: OverrideGroup, text: string): void {
    justifications.value = { ...justifications.value, [group.check]: text }
    if (group.check in edits.value.overrides) {
        edits.value = {
            ...edits.value,
            overrides: { ...edits.value.overrides, [group.check]: text },
        }
    }
}

function inputText(event: Event): string {
    return event.target instanceof HTMLInputElement ? event.target.value : ''
}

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

/** Sends the edits; an edit made while they are sent stays pending. */
async function apply(): Promise<void> {
    const applied = edits.value
    const body = batchRequest(applied, props.jobs)
    const done =
        body !== null && (await sent(() => postBatch({ body, throwOnError: true })))
    edits.value = done && edits.value === applied ? NO_EDITS : edits.value
}

async function undo(): Promise<void> {
    await sent(() => postUndo({ body: {}, throwOnError: true }))
}
</script>

<template>
    <article class="panel detail bulk-editor" aria-labelledby="bulk-title">
        <header class="bulk-head">
            <h2 id="bulk-title" class="detail-title" tabindex="-1">
                Editing {{ jobs.length }} releases
            </h2>
            <CollapsibleRoot class="bulk-selection">
                <CollapsibleTrigger class="check-summary" data-test="bulk-selection"
                    ><span class="group-chevron"><AppIcon name="chevron" /></span
                    ><span>Selected releases</span></CollapsibleTrigger
                >
                <CollapsibleContent>
                    <ul class="plain-list bulk-names">
                        <li v-for="job in jobs" :key="job.id">
                            {{ job.release.name }}
                        </li>
                    </ul>
                </CollapsibleContent>
            </CollapsibleRoot>
        </header>
        <div class="detail-main">
            <p v-if="chosen.length < jobs.length" class="field-source">
                {{ jobs.length - chosen.length }} of {{ jobs.length }} releases are not
                ready; the category, genres, and Replace change the
                {{ chosen.length }} ready releases.
            </p>
            <template v-if="chosen.length > 0">
                <div class="form-row" data-test="bulk-category">
                    <span class="field-label">Category</span>
                    <div class="form-control">
                        <CategoryPicker
                            :model-value="edits.category ?? category.shared ?? ''"
                            :options="queue.category_options"
                            :proposal="null"
                            :placeholder="categoryPlaceholder"
                            @update:model-value="setCategory"
                        />
                    </div>
                </div>
                <div class="form-row" data-test="bulk-genres">
                    <span id="bulk-genres-label" class="field-label">Genres</span>
                    <div class="form-control">
                        <ul
                            v-if="genres.length > 0"
                            class="tristate-list"
                            aria-labelledby="bulk-genres-label"
                        >
                            <li v-for="item in genres" :key="item.value">
                                <AppCheckbox
                                    :checked="checkedOf(editedState(item, edits))"
                                    :data-test="`genre-${item.value}`"
                                    @toggle="edits = toggleGenre(edits, item)"
                                    >{{ item.value }}
                                    <span class="tristate-count"
                                        >· {{ item.count }} of {{ item.total }}</span
                                    ></AppCheckbox
                                >
                            </li>
                        </ul>
                        <GenrePicker
                            :model-value="newGenres"
                            :options="queue.genre_options"
                            :proposals="[]"
                            @update:model-value="setNewGenres"
                        />
                    </div>
                </div>
                <div v-if="replace.total > 0" class="form-row">
                    <span class="field-label">Replace</span>
                    <div class="form-control">
                        <AppCheckbox
                            :checked="checkedOf(flagState(edits.replace, replace))"
                            data-test="bulk-replace"
                            @toggle="
                                edits = {
                                    ...edits,
                                    replace: toggledFlag(edits.replace, replace),
                                }
                            "
                            >Replace the library album
                            <span class="tristate-count"
                                >· {{ replace.count }} of {{ replace.total }}</span
                            ></AppCheckbox
                        >
                    </div>
                </div>
            </template>
            <section
                v-if="groups.length > 0"
                class="bulk-overrides"
                aria-label="Overrides"
            >
                <div
                    v-for="group in groups"
                    :key="group.check"
                    class="form-row"
                    :data-test="`bulk-override-${group.check}`"
                >
                    <span class="field-label"
                        >{{ group.label }} failed in {{ group.jobs.length }} of
                        {{ group.total }}</span
                    >
                    <div class="form-control">
                        <template v-if="group.control === 'none'">
                            <p class="field-source">No override accepts it:</p>
                            <ul class="plain-list">
                                <li v-for="job in group.jobs" :key="job.id">
                                    {{ job.release.name }}
                                </li>
                            </ul>
                        </template>
                        <template v-else>
                            <input
                                v-if="group.control === 'justify'"
                                class="input"
                                type="text"
                                :aria-label="`Justification for ${group.label}`"
                                :value="justification(group)"
                                @change="event => justify(group, inputText(event))"
                            />
                            <AppCheckbox
                                :checked="group.check in edits.overrides"
                                :data-test="`override-all-${group.check}`"
                                @toggle="toggleOverride(group)"
                                >Override on all {{ group.jobs.length }}</AppCheckbox
                            >
                        </template>
                    </div>
                </div>
            </section>
            <section class="bulk-pending" aria-labelledby="bulk-pending-title">
                <h3 id="bulk-pending-title" class="field-label">Pending changes</h3>
                <ul v-if="pending.length > 0" class="plain-list" data-test="bulk-pending">
                    <li v-for="line in pending" :key="line">{{ line }}</li>
                </ul>
                <p v-else class="field-source">No change yet.</p>
                <div class="detail-actions">
                    <ActionButton
                        test="bulk-apply"
                        primary
                        :enabled="pending.length > 0"
                        reason="No change is pending."
                        @act="apply"
                    >
                        Apply
                    </ActionButton>
                    <ActionButton
                        test="undo"
                        :enabled="queue.undo !== null"
                        reason="No batch of changes is left to undo."
                        @act="undo"
                    >
                        {{ queue.undo ? `Undo: ${queue.undo}` : 'Undo' }}
                    </ActionButton>
                </div>
                <RequestError v-if="refused" :error="refused" />
            </section>
        </div>
    </article>
</template>
