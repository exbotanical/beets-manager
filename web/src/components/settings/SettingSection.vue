<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import { computed, ref } from 'vue'

import { childOf, isRecord } from '../../queries/settings'
import AppIcon from '../common/AppIcon.vue'

import { useSettingsForm } from './form'
import { sectionLabel, settingLabel } from './labels'
import { ownProblems, problemsWithin, problemText } from './problems'
import { isSection, sectionId, setCount, unsavedCount } from './sections'
import SettingField from './SettingField.vue'

import type { TomlValue } from '../../api/generated/types.gen'
import type { SchemaNode } from '../../queries/settings'

// A table of config.toml as a card that collapses: its settings, and its tables as
// sections within it.
const props = withDefaults(
    defineProps<{
        path: string[]
        // The dotted key of the table in the schema, with `*` for each entry name.
        schemaPath: string[]
        node: SchemaNode
        value: TomlValue | undefined
        user: TomlValue | undefined
        label: string
        description?: string
        level?: number
        // Whether a save that changes the table restarts the server.
        restarts?: boolean
    }>(),
    { description: '', level: 1, restarts: false },
)

/** A setting or a table of this table, with what its row or card shows. */
interface Child {
    key: string
    node: SchemaNode
    label: string
    tomlKey: null | string
    help: string
    schemaPath: string[]
}

const form = useSettingsForm()
const adding = ref(false)
const newKey = ref('')
const addedKeys = ref<string[]>([])

const id = computed(() => sectionId(props.path))
const open = computed({
    get: () => form.sections.isOpen(id.value),
    set: next => {
        form.sections.setOpen(id.value, next)
    },
})
const table = computed(() =>
    props.node.kind === 'nullable' ? props.node.inner : props.node,
)
const nullable = computed(() => props.node.kind === 'nullable')
const present = computed(
    () => !nullable.value || props.value !== undefined || adding.value,
)
const setValues = computed(() => setCount(props.user))
const unsaved = computed(() => unsavedCount(form.edits.value, props.path))
const errorCount = computed(() => problemsWithin(form.problems.value, props.path).length)
const children = computed<Child[]>(() => {
    const node = table.value
    if (node.kind === 'object') {
        return node.properties.map(([key, child]) => propertyChild(key, child))
    }
    if (node.kind !== 'map') {
        return []
    }
    const keys = isRecord(props.value) ? Object.keys(props.value) : []
    return [...keys, ...addedKeys.value.filter(key => !keys.includes(key))].map(key => ({
        key,
        node: node.value,
        label: key,
        tomlKey: null,
        help: '',
        schemaPath: [...props.schemaPath, '*'],
    }))
})

// The errors within the table that no shown setting or table shows.
const ownErrors = computed(() => {
    const shown = present.value ? children.value.map(child => child.key) : []
    return ownProblems(form.problems.value, props.path, shown).map(problem =>
        problemText(problem, props.path),
    )
})

function propertyChild(key: string, node: SchemaNode): Child {
    const schemaPath = [...props.schemaPath, key]
    const dotted = schemaPath.join('.')
    const described = table.value.kind === 'object' ? table.value.descriptions[key] : ''
    return {
        key,
        node,
        label: isSection(node) ? sectionLabel(dotted, key) : settingLabel(key),
        tomlKey: key,
        help: described ?? '',
        schemaPath,
    }
}

function addKey(): void {
    const key = newKey.value.trim()
    if (key) {
        addedKeys.value = [...addedKeys.value, key]
        newKey.value = ''
    }
}

// Drops the table's pending edits; a table that config.toml sets is removed from it.
function remove(): void {
    adding.value = false
    form.discard(props.path)
    if (props.user !== undefined) {
        form.change(props.path, null)
    }
}
</script>

<template>
    <CollapsibleRoot
        v-model:open="open"
        as="section"
        class="setting-section"
        :data-level="level"
        :data-test="`section-${id}`"
    >
        <header class="section-head">
            <component :is="level === 1 ? 'h2' : 'h3'" class="section-heading">
                <CollapsibleTrigger
                    class="section-trigger"
                    :aria-describedby="description ? `${id}-description` : undefined"
                    ><span class="group-chevron"><AppIcon name="chevron" /></span
                    ><span class="section-label">{{ label }}</span
                    ><code class="setting-key">[{{ id }}]</code></CollapsibleTrigger
                >
            </component>
            <span class="section-counts">
                <span v-if="restarts" class="count-tag" data-tone="warn"
                    >Saving restarts the server</span
                >
                <span v-if="setValues > 0" class="count-tag"
                    >{{ setValues }} in config.toml</span
                >
                <span v-if="unsaved > 0" class="count-tag" data-tone="accent"
                    >{{ unsaved }} unsaved</span
                >
                <span
                    v-if="errorCount > 0"
                    class="count-tag"
                    data-tone="danger"
                    data-test="section-errors"
                    >{{
                        errorCount === 1 ? '1 error' : `${String(errorCount)} errors`
                    }}</span
                >
            </span>
            <p v-if="description" :id="`${id}-description`" class="section-description">
                {{ description }}
            </p>
            <ul v-if="ownErrors.length > 0" class="section-errors" role="list">
                <li v-for="text in ownErrors" :key="text" class="error">{{ text }}</li>
            </ul>
        </header>
        <CollapsibleContent class="section-body">
            <template v-if="present">
                <template v-for="child in children" :key="child.key">
                    <SettingSection
                        v-if="isSection(child.node)"
                        :path="[...path, child.key]"
                        :schema-path="child.schemaPath"
                        :node="child.node"
                        :value="childOf(value, child.key)"
                        :user="childOf(user, child.key)"
                        :label="child.label"
                        :description="child.help"
                        :level="level + 1"
                    />
                    <SettingField
                        v-else
                        :path="[...path, child.key]"
                        :node="child.node"
                        :value="childOf(value, child.key)"
                        :user="childOf(user, child.key)"
                        :label="child.label"
                        :toml-key="child.tomlKey"
                        :help="child.help"
                        :schema-key="child.schemaPath.join('.')"
                    />
                </template>
                <div v-if="table.kind === 'map'" class="section-actions">
                    <input
                        v-model="newKey"
                        class="input"
                        type="text"
                        :aria-label="`New key of ${label}`"
                        placeholder="New key"
                        @keydown.enter.prevent="addKey"
                    />
                    <button type="button" class="btn" @click="addKey">
                        <AppIcon name="plus" />Add
                    </button>
                </div>
                <div v-if="nullable" class="section-actions">
                    <button type="button" class="btn btn-quiet" @click="remove">
                        Remove {{ label.toLowerCase() }}
                    </button>
                </div>
            </template>
            <div v-else class="section-actions">
                <span class="section-empty">Not set.</span>
                <button type="button" class="btn" @click="adding = true">
                    <AppIcon name="plus" />Add {{ label.toLowerCase() }}
                </button>
            </div>
            <slot />
        </CollapsibleContent>
    </CollapsibleRoot>
</template>
