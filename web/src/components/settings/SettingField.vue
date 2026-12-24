<script setup lang="ts">
import {
    SwitchRoot,
    SwitchThumb,
    TagsInputInput,
    TagsInputItem,
    TagsInputItemDelete,
    TagsInputItemText,
    TagsInputRoot,
} from 'reka-ui'
import { computed, ref } from 'vue'

import { editKey } from '../../queries/settings'
import AppIcon from '../common/AppIcon.vue'

import { useSettingsForm } from './form'
import { optionLabel } from './labels'
import { problemsWithin, problemText } from './problems'
import { fieldSource } from './sections'

import type { EditValue, TomlValue } from '../../api/generated/types.gen'
import type { SchemaNode } from '../../queries/settings'
import type { FieldSource } from './sections'

// One setting of a table: its label, its control, and where its value comes from.
const props = withDefaults(
    defineProps<{
        path: string[]
        node: SchemaNode
        value: TomlValue | undefined
        // The value that config.toml sets, or undefined when the default applies.
        user: TomlValue | undefined
        label: string
        // The TOML key, which the label of a named entry already is.
        tomlKey?: null | string
        help?: string
        // The dotted key in the schema, with `*` for each entry name.
        schemaKey?: string
    }>(),
    { tomlKey: null, help: '', schemaKey: '' },
)

const SOURCES: Readonly<Record<FieldSource, string>> = {
    default: 'Default',
    config: 'In config.toml',
    edited: 'Unsaved',
    removed: 'Resets on save',
}

const form = useSettingsForm()
const pathMode = ref(typeof props.value === 'string')

const id = computed(() => props.path.join('.'))
const control = computed(() =>
    props.node.kind === 'nullable' ? props.node.inner : props.node,
)
const nullable = computed(() => props.node.kind === 'nullable')
const source = computed(() =>
    fieldSource(form.edits.value.get(editKey(props.path)), props.user),
)
const errors = computed(() =>
    problemsWithin(form.problems.value, props.path).map(problem =>
        problemText(problem, props.path),
    ),
)
// The attributes that tie the control to the field's errors.
const invalid = computed(() =>
    errors.value.length > 0
        ? { 'aria-invalid': true, 'aria-describedby': `${id.value}-errors` }
        : {},
)
const undoes = computed(() => source.value === 'edited' || source.value === 'removed')
const listValue = computed(() =>
    Array.isArray(props.value) ? props.value.map(String) : [],
)
const textValue = computed(() => {
    if (typeof props.value === 'string') {
        return props.value
    }
    return props.value === undefined ? '' : JSON.stringify(props.value)
})

function change(value: EditValue | null): void {
    form.change(props.path, value)
}

function inputText(event: Event): string {
    return event.target instanceof HTMLInputElement ||
        event.target instanceof HTMLSelectElement
        ? event.target.value
        : ''
}

function changeText(event: Event): void {
    const text = inputText(event)
    change(text === '' && nullable.value ? null : text)
}

function changeNumber(event: Event, integer: boolean): void {
    const text = inputText(event)
    if (text === '' && nullable.value) {
        change(null)
        return
    }
    const parsed = integer ? Number.parseInt(text, 10) : Number.parseFloat(text)
    if (!Number.isNaN(parsed)) {
        change(parsed)
    }
}

function changeList(values: unknown, numbers: boolean): void {
    const items = Array.isArray(values) ? values.map(String) : []
    change(numbers ? items.map(Number).filter(item => !Number.isNaN(item)) : items)
}

function reset(): void {
    if (undoes.value) {
        form.discard(props.path)
    } else {
        change(null)
    }
}
</script>

<template>
    <div
        class="setting"
        :data-source="source"
        :data-invalid="errors.length > 0 || undefined"
        :data-test="`setting-${id}`"
    >
        <div class="setting-meta">
            <label class="setting-label" :for="id">{{ label }}</label>
            <code v-if="tomlKey" class="setting-key">{{ tomlKey }}</code>
            <p v-if="help" class="setting-help">{{ help }}</p>
        </div>
        <div class="setting-control">
            <SwitchRoot
                v-if="control.kind === 'boolean'"
                :id="id"
                v-bind="invalid"
                class="switch"
                :model-value="value === true"
                @update:model-value="checked => change(checked)"
            >
                <SwitchThumb class="switch-thumb" />
            </SwitchRoot>
            <input
                v-else-if="control.kind === 'number'"
                :id="id"
                v-bind="invalid"
                class="input"
                type="number"
                :value="value"
                :placeholder="nullable ? 'Not set' : undefined"
                @change="
                    event =>
                        changeNumber(event, control.kind === 'number' && control.integer)
                "
            />
            <select
                v-else-if="control.kind === 'enum'"
                :id="id"
                v-bind="invalid"
                class="input"
                :value="value"
                @change="event => change(inputText(event))"
            >
                <option v-for="option in control.options" :key="option" :value="option">
                    {{ optionLabel(schemaKey, option) }}
                </option>
            </select>
            <template
                v-else-if="control.kind === 'listOrPath' || control.kind === 'list'"
            >
                <span
                    v-if="control.kind === 'listOrPath'"
                    class="choice-toggle"
                    role="radiogroup"
                    :aria-label="`${label}: a list or a file path`"
                    data-test="list-or-path"
                >
                    <label
                        ><input
                            v-model="pathMode"
                            type="radio"
                            :value="false"
                        />List</label
                    >
                    <label
                        ><input v-model="pathMode" type="radio" :value="true" />File
                        path</label
                    >
                </span>
                <input
                    v-if="control.kind === 'listOrPath' && pathMode"
                    :id="id"
                    v-bind="invalid"
                    class="input"
                    type="text"
                    :value="typeof value === 'string' ? value : ''"
                    @change="changeText"
                />
                <TagsInputRoot
                    v-else
                    class="chips-input"
                    :model-value="listValue"
                    add-on-blur
                    data-test="list"
                    @update:model-value="
                        values =>
                            changeList(values, control.kind === 'list' && control.numbers)
                    "
                >
                    <TagsInputItem
                        v-for="item in listValue"
                        :key="item"
                        :value="item"
                        class="chip"
                    >
                        <TagsInputItemText />
                        <TagsInputItemDelete
                            class="chip-remove"
                            :aria-label="`Remove ${item}`"
                            ><AppIcon name="close"
                        /></TagsInputItemDelete>
                    </TagsInputItem>
                    <TagsInputInput :id="id" v-bind="invalid" placeholder="Add a value" />
                </TagsInputRoot>
            </template>
            <input
                v-else
                :id="id"
                v-bind="invalid"
                class="input"
                type="text"
                :value="textValue"
                :placeholder="nullable ? 'Not set' : undefined"
                @change="changeText"
            />
            <ul v-if="errors.length > 0" :id="`${id}-errors`" class="setting-errors">
                <li v-for="text in errors" :key="text" class="error">{{ text }}</li>
            </ul>
        </div>
        <div class="setting-source">
            <span class="source-tag" :data-source="source">{{ SOURCES[source] }}</span>
            <button
                type="button"
                class="btn btn-quiet btn-compact"
                :disabled="source === 'default'"
                :aria-label="
                    undoes
                        ? `Undo the change to ${label}`
                        : `Reset ${label} to its default`
                "
                @click="reset"
            >
                <AppIcon name="replay" />{{ undoes ? 'Undo' : 'Reset' }}
            </button>
        </div>
    </div>
</template>
