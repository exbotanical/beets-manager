<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed, ref } from 'vue'

import { ApiError } from '../../api/client'
import { postBatch, postUndo } from '../../api/generated/sdk.gen'
import AppIcon from '../common/AppIcon.vue'
import CategoryPicker from '../pickers/CategoryPicker.vue'
import GenrePicker from '../pickers/GenrePicker.vue'

import {
    batchRequest,
    categorySummary,
    chosenReleases,
    editedState,
    flagState,
    flagTally,
    genreTallies,
    NO_EDITS,
    overrideGroups,
    pendingChanges,
    toggledFlag,
    toggleGenre,
} from './bulk'
import TriStateBox from './TriStateBox.vue'

import type { ReleaseView, RunView } from '../../api/generated/types.gen'
import type { BulkEdits, OverrideGroup } from './bulk'

// Changes every selected release of a review at once; Apply sends the edits as one
// batch, which Undo reverts.
const props = defineProps<{ releases: ReleaseView[]; run: RunView }>()

const edits = ref<BulkEdits>(NO_EDITS)
// The justification of each check's override, until it is sent.
const justifications = ref<Record<string, string>>({})
const refused = ref<null | string>(null)

const chosen = computed(() => chosenReleases(props.releases))
const category = computed(() => categorySummary(props.releases))
const genres = computed(() => genreTallies(props.releases))
const listed = computed(() => new Set(genres.value.map(item => item.value)))
const newGenres = computed(() =>
    edits.value.added.filter(genre => !listed.value.has(genre)),
)
const replace = computed(() => flagTally(props.releases, 'replace'))
const include = computed(() => flagTally(props.releases, 'include'))
const groups = computed(() => overrideGroups(props.releases))
const pending = computed(() => pendingChanges(edits.value, props.releases))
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
        return true
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error.message
        return false
    }
}

/** Sends the edits; an edit made while they are sent stays pending. */
async function apply(): Promise<void> {
    const applied = edits.value
    const body = batchRequest(applied, props.releases)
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
                Editing {{ releases.length }} releases
            </h2>
            <CollapsibleRoot class="bulk-selection">
                <CollapsibleTrigger class="check-summary" data-test="bulk-selection"
                    ><span class="group-chevron"><AppIcon name="chevron" /></span
                    ><span>Selected releases</span></CollapsibleTrigger
                >
                <CollapsibleContent>
                    <ul class="plain-list bulk-names">
                        <li v-for="release in releases" :key="release.id">
                            {{ release.name }}
                        </li>
                    </ul>
                </CollapsibleContent>
            </CollapsibleRoot>
        </header>
        <div class="detail-main">
            <p v-if="chosen.length < releases.length" class="field-source">
                {{ releases.length - chosen.length }} of {{ releases.length }} releases
                are not ready; the category, genres, Replace, and Import change the
                {{ chosen.length }} ready releases.
            </p>
            <template v-if="chosen.length > 0">
                <div class="form-row" data-test="bulk-category">
                    <span class="field-label">Category</span>
                    <div class="form-control">
                        <CategoryPicker
                            :model-value="edits.category ?? category.shared ?? ''"
                            :options="run.category_options"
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
                                <TriStateBox
                                    :state="editedState(item, edits)"
                                    :data-test="`genre-${item.value}`"
                                    @toggle="edits = toggleGenre(edits, item)"
                                    >{{ item.value }}
                                    <span class="tristate-count"
                                        >· {{ item.count }} of {{ item.total }}</span
                                    ></TriStateBox
                                >
                            </li>
                        </ul>
                        <GenrePicker
                            :model-value="newGenres"
                            :options="run.genre_options"
                            :proposals="[]"
                            @update:model-value="setNewGenres"
                        />
                    </div>
                </div>
                <div class="form-row">
                    <span class="field-label">Import</span>
                    <div class="form-control">
                        <TriStateBox
                            :state="flagState(edits.include, include)"
                            data-test="bulk-include"
                            @toggle="
                                edits = {
                                    ...edits,
                                    include: toggledFlag(edits.include, include),
                                }
                            "
                            >Import this release
                            <span class="tristate-count"
                                >· {{ include.count }} of {{ include.total }}</span
                            ></TriStateBox
                        >
                        <TriStateBox
                            v-if="replace.total > 0"
                            :state="flagState(edits.replace, replace)"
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
                            ></TriStateBox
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
                        >{{ group.label }} failed in {{ group.releases.length }} of
                        {{ group.total }}</span
                    >
                    <div class="form-control">
                        <template v-if="group.control === 'none'">
                            <p class="field-source">No override accepts it:</p>
                            <ul class="plain-list">
                                <li v-for="release in group.releases" :key="release.id">
                                    {{ release.name }}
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
                            <TriStateBox
                                :state="group.check in edits.overrides ? 'all' : 'none'"
                                :data-test="`override-all-${group.check}`"
                                @toggle="toggleOverride(group)"
                                >Override on all {{ group.releases.length }}</TriStateBox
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
                    <button
                        type="button"
                        class="btn btn-primary"
                        data-test="bulk-apply"
                        :disabled="pending.length === 0"
                        @click="apply"
                    >
                        Apply
                    </button>
                    <button
                        type="button"
                        class="btn btn-ghost"
                        data-test="undo"
                        :disabled="!run.undo"
                        @click="undo"
                    >
                        {{ run.undo ? `Undo: ${run.undo}` : 'Undo' }}
                    </button>
                </div>
                <p v-if="refused" class="error" role="alert">{{ refused }}</p>
            </section>
        </div>
    </article>
</template>
