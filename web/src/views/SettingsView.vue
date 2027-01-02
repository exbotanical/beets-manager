<script setup lang="ts">
import { useQueryCache } from '@pinia/colada'
import { computed, provide, ref, shallowRef } from 'vue'

import { ApiError } from '../api/client'
import { postKnownGenres, putSettings } from '../api/generated/sdk.gen'
import AppearancePicker from '../components/settings/AppearancePicker.vue'
import { SETTINGS_FORM } from '../components/settings/form'
import { sectionLabel } from '../components/settings/labels'
import { refusedProblems } from '../components/settings/problems'
import { sectionIds, useSectionState } from '../components/settings/sections'
import SettingSection from '../components/settings/SettingSection.vue'
import { childOf, editKey, isRecord, schemaNode, useSettings } from '../queries/settings'

import type {
    EditValue,
    SettingProblemView,
    SettingsEdit,
    TomlTable,
} from '../api/generated/types.gen'
import type { SchemaNode } from '../queries/settings'

// The tables that a save restarts the server for, and the table listed first.
const RESTARTS: ReadonlySet<string> = new Set(['beets', 'lookup'])
const FIRST = 'web'

const settings = useSettings()
const queryCache = useQueryCache()
const sections = useSectionState(globalThis.localStorage)
const edits = shallowRef<ReadonlyMap<string, SettingsEdit>>(new Map())
const message = ref<null | string>(null)
const refused = ref<null | string>(null)
const problems = shallowRef<readonly SettingProblemView[]>([])
const added = ref<null | string[]>(null)
const primeError = ref<null | string>(null)
// Each Discard and each save remounts the sections, which drops their drafts.
const generation = ref(0)

const root = computed(() => {
    const schema = settings.data.value?.schema
    if (!schema) {
        return null
    }
    const defs = isRecord(schema.$defs) ? schema.$defs : {}
    return schemaNode(schema, defs)
})
const descriptions = computed(() =>
    root.value?.kind === 'object' ? root.value.descriptions : {},
)
const tables = computed<[string, SchemaNode][]>(() => {
    const properties = root.value?.kind === 'object' ? root.value.properties : []
    return [
        ...properties.filter(([table]) => table === FIRST),
        ...properties.filter(([table]) => table !== FIRST),
    ]
})
const effective = computed(() =>
    draft(settings.data.value?.effective ?? {}, [...edits.value.values()]),
)
const allSections = computed(() =>
    tables.value.flatMap(([table, node]) =>
        sectionIds([table], node, childOf(effective.value, table)),
    ),
)
const unsavedText = computed(() => {
    const count = edits.value.size
    if (count === 0) {
        return 'No unsaved changes'
    }
    return count === 1 ? '1 unsaved change' : `${String(count)} unsaved changes`
})

provide(SETTINGS_FORM, { edits, problems, sections, change: changed, discard })

function changed(path: string[], value: EditValue | null): void {
    const next = new Map(edits.value)
    next.set(editKey(path), { path, value })
    edits.value = next
    message.value = null
}

function discard(path: string[]): void {
    const own = editKey(path)
    const within = editKey([...path, ''])
    edits.value = new Map(
        [...edits.value].filter(([key]) => key !== own && !key.startsWith(within)),
    )
}

/** Drops every pending edit, and remounts the sections, which drops their drafts. */
function discardAll(): void {
    edits.value = new Map()
    refused.value = null
    problems.value = []
    generation.value += 1
}

async function save(): Promise<void> {
    message.value = null
    refused.value = null
    problems.value = []
    const sent = edits.value
    try {
        const { data } = await putSettings({
            body: { edits: [...sent.values()] },
            throwOnError: true,
        })
        forget(sent)
        message.value = data.restart
            ? 'Saved; the server restarts to apply [beets] and [lookup].'
            : 'Saved.'
        await settings.refetch()
        // A remount drops each added key without a value, which the saved file lacks.
        generation.value += 1
        await queryCache.invalidateQueries({ key: ['appearance'] })
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        refused.value = error.message
        problems.value = refusedProblems(error.body)
    }
}

/** Removes the edits that a save sent; an edit made while it was sent stays pending. */
function forget(sent: ReadonlyMap<string, SettingsEdit>): void {
    edits.value = new Map(
        [...edits.value].filter(([key, edit]) => sent.get(key) !== edit),
    )
}

async function primeKnownGenres(): Promise<void> {
    primeError.value = null
    try {
        const { data } = await postKnownGenres({ body: {}, throwOnError: true })
        added.value = data.added
    } catch (error) {
        if (!(error instanceof ApiError)) {
            throw error
        }
        primeError.value = error.message
        return
    }
    await settings.refetch()
}

/** Returns the effective values with each pending edit applied; a removal shows no value. */
function draft(table: TomlTable, pending: SettingsEdit[]): TomlTable {
    let result = table
    for (const edit of pending) {
        result = withValue(result, edit.path, edit.value)
    }
    return result
}

function withValue(table: TomlTable, path: string[], value: EditValue | null): TomlTable {
    const [key, ...rest] = path
    if (key === undefined) {
        return table
    }
    const next: TomlTable = { ...table }
    if (rest.length === 0) {
        if (value === null) {
            delete next[key]
        } else {
            next[key] = value
        }
        return next
    }
    const child = childOf(table, key)
    next[key] = withValue(isRecord(child) ? child : {}, rest, value)
    return next
}
</script>

<template>
    <section class="panel settings">
        <div class="panel-head">
            <h1 class="panel-title">Settings</h1>
            <div v-if="settings.data.value" class="panel-tools">
                <button
                    type="button"
                    class="btn btn-quiet"
                    data-test="expand-all"
                    @click="sections.setAll(allSections, true)"
                >
                    Expand all
                </button>
                <button
                    type="button"
                    class="btn btn-quiet"
                    data-test="collapse-all"
                    @click="sections.setAll(allSections, false)"
                >
                    Collapse all
                </button>
            </div>
        </div>
        <div class="panel-body">
            <p v-if="settings.error.value" class="error">
                {{ settings.error.value.message }}
            </p>
            <form
                v-else-if="settings.data.value"
                class="settings-form"
                @submit.prevent="save"
            >
                <div :key="generation" class="settings-sections">
                    <SettingSection
                        v-for="[table, node] in tables"
                        :key="table"
                        :path="[table]"
                        :schema-path="[table]"
                        :node="node"
                        :value="childOf(effective, table)"
                        :user="childOf(settings.data.value.user, table)"
                        :label="sectionLabel(table, table)"
                        :description="descriptions[table] ?? ''"
                        :restarts="RESTARTS.has(table)"
                    >
                        <AppearancePicker v-if="table === 'appearance'" />
                        <div v-if="table === 'vocabulary'" class="section-actions">
                            <button
                                type="button"
                                class="btn"
                                data-test="known-genres"
                                @click="primeKnownGenres"
                            >
                                Add the library's genres to known genres
                            </button>
                            <p
                                v-if="primeError"
                                class="error"
                                role="alert"
                                data-test="known-genres-error"
                            >
                                {{ primeError }}
                            </p>
                            <p v-if="added" class="section-note" role="status">
                                {{
                                    added.length > 0
                                        ? `Added ${added.join(', ')}.`
                                        : 'No genre was added.'
                                }}
                            </p>
                        </div>
                    </SettingSection>
                </div>
                <div class="savebar" data-test="savebar">
                    <div class="savebar-status">
                        <span
                            class="savebar-count"
                            :data-unsaved="edits.size > 0 || undefined"
                            >{{ unsavedText }}</span
                        >
                        <p v-if="message" role="status">{{ message }}</p>
                        <p v-if="refused" class="error" role="alert">{{ refused }}</p>
                    </div>
                    <div class="savebar-actions">
                        <button
                            type="button"
                            class="btn"
                            :disabled="edits.size === 0"
                            @click="discardAll"
                        >
                            Discard
                        </button>
                        <button
                            type="submit"
                            class="btn btn-primary"
                            :disabled="edits.size === 0"
                        >
                            Save
                        </button>
                    </div>
                </div>
            </form>
            <div v-else class="settings-loading" aria-busy="true">
                <span v-for="index in 4" :key="index" class="skeleton" />
            </div>
        </div>
    </section>
</template>
