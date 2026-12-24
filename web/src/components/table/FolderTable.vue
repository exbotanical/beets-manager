<script setup lang="ts">
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from 'reka-ui'
import {
    computed,
    nextTick,
    onMounted,
    onUnmounted,
    ref,
    useTemplateRef,
    watch,
} from 'vue'

import { shortcutOf } from '../../lib/keys/shortcuts'
import AppIcon from '../common/AppIcon.vue'
import KeyHint from '../common/KeyHint.vue'

import { importBlocked } from './descriptions'
import ReleaseRow from './ReleaseRow.vue'
import { importable, notImportable, reviewable } from './rows'
import { ranged, toggled } from './selection'

import type { RunView } from '../../api/generated/types.gen'
import type { Shortcut } from '../../lib/keys/shortcuts'
import type { TableMode, TableRow } from './rows'

const props = withDefaults(
    defineProps<{
        rows: TableRow[]
        mode: TableMode
        run: null | RunView
        loading?: boolean
        // The row whose detail is open beside the table.
        opened?: null | string
    }>(),
    { loading: false, opened: null },
)
const emit = defineEmits<{ import: [ids: string[]]; open: [id: string]; close: [] }>()
const selected = defineModel<string[]>('selected', { default: () => [] })

const SKELETON_ROWS = 6
// Enter on these activates them, so it opens no detail.
const ACTIVATED_BY_ENTER = 'a, button, summary, [role=button]'

const filter = ref('')
const anchor = ref<null | string>(null)
const current = ref<null | string>(null)
const filterInput = useTemplateRef<HTMLInputElement>('filter-input')
const body = useTemplateRef<HTMLTableSectionElement>('body')

const matching = computed(() => {
    const text = filter.value.toLowerCase()
    return props.rows.filter(row => row.name.toLowerCase().includes(text))
})
const listed = computed(() => matching.value.filter(row => !notImportable(row)))
const refused = computed(() => matching.value.filter(row => notImportable(row)))
const importableRows = computed(() => props.rows.filter(row => importable(row)))
const currentRow = computed(() => listed.value.find(row => row.id === current.value))
// The opened row is the current one, so j and k step from it.
watch(
    () => props.opened,
    opened => {
        if (opened !== null) {
            current.value = opened
        }
    },
)
const blocked = computed(() => importBlocked(props.run))
const canSelectMatching = computed(() => props.mode === 'import')
const canImportSelected = computed(
    () => props.mode === 'import' && selected.value.length > 0,
)
const canImportAll = computed(
    () => props.mode === 'import' && importableRows.value.length > 0,
)

function selectable(row: TableRow): boolean {
    return props.mode === 'import'
        ? importable(row)
        : props.mode === 'review' && reviewable(row)
}

function select(row: TableRow, range: boolean): void {
    const previous = anchor.value
    if (range && previous !== null) {
        const byId = new Map(listed.value.map(listedRow => [listedRow.id, listedRow]))
        selected.value = ranged(
            listed.value.map(listedRow => listedRow.id),
            previous,
            row.id,
            selected.value,
            id => {
                const found = byId.get(id)
                return found !== undefined && selectable(found)
            },
        )
    } else {
        selected.value = toggled(selected.value, row.id)
    }
    anchor.value = row.id
}

// A click on a name opens the row's detail, or closes it when it is open.
function named(row: TableRow): void {
    if (props.opened === row.id) {
        emit('close')
    } else {
        emit('open', row.id)
    }
}

function selectMatching(): void {
    selected.value = listed.value.filter(row => selectable(row)).map(row => row.id)
}

function importSelected(): void {
    emit(
        'import',
        props.rows.filter(row => selected.value.includes(row.id)).map(row => row.id),
    )
}

function importAll(): void {
    emit(
        'import',
        importableRows.value.map(row => row.id),
    )
}

async function move(step: number): Promise<void> {
    const ids = listed.value.map(row => row.id)
    const index = current.value === null ? -1 : ids.indexOf(current.value)
    const next =
        ids[index === -1 ? 0 : Math.min(ids.length - 1, Math.max(0, index + step))]
    if (next === undefined) {
        return
    }
    current.value = next
    if (props.opened !== null && listed.value.some(row => row.id === next)) {
        emit('open', next)
    }
    await nextTick()
    body.value?.querySelector<HTMLElement>(`[data-row-id="${next}"]`)?.focus()
}

function selectCurrent(range: boolean): boolean {
    const row = currentRow.value
    if (!row || !selectable(row)) {
        return false
    }
    select(row, range)
    return true
}

function openCurrent(target: EventTarget | null): boolean {
    const row = currentRow.value
    if (!row || (target instanceof Element && target.closest(ACTIVATED_BY_ENTER))) {
        return false
    }
    emit('open', row.id)
    return true
}

function runIf(allowed: boolean, action: () => void): boolean {
    if (allowed) {
        action()
    }
    return allowed
}

/** Runs a shortcut's action; returns whether the shortcut applies here. */
function act(shortcut: Shortcut, target: EventTarget | null): boolean {
    switch (shortcut) {
        case 'next':
        case 'previous': {
            void move(shortcut === 'next' ? 1 : -1)
            return true
        }
        case 'toggle-select':
        case 'select-range': {
            return selectCurrent(shortcut === 'select-range')
        }
        case 'open': {
            return openCurrent(target)
        }
        case 'close': {
            return runIf(props.opened !== null, () => emit('close'))
        }
        case 'filter': {
            filterInput.value?.focus()
            return true
        }
        case 'select-matching': {
            return runIf(canSelectMatching.value, selectMatching)
        }
        case 'import-selected': {
            return runIf(canImportSelected.value, importSelected)
        }
        case 'import-all': {
            return runIf(canImportAll.value, importAll)
        }
        default: {
            return false
        }
    }
}

function pressed(event: KeyboardEvent): void {
    const shortcut = shortcutOf(event)
    if (shortcut !== null && act(shortcut, event.target)) {
        event.preventDefault()
    }
}

// The bulk bar selects the matching rows, which only the table can filter.
defineExpose({ selectMatching })

onMounted(() => {
    globalThis.addEventListener('keydown', pressed)
})
onUnmounted(() => {
    globalThis.removeEventListener('keydown', pressed)
})
</script>

<template>
    <div class="toolbar">
        <label class="filter">
            <AppIcon name="search" />
            <input
                ref="filter-input"
                v-model="filter"
                type="search"
                placeholder="Filter by name"
                aria-label="Filter"
                aria-keyshortcuts="/"
            />
            <KeyHint :keys="['/']" />
        </label>
        <div class="toolbar-actions">
            <button
                type="button"
                class="btn"
                data-test="select-matching"
                aria-keyshortcuts="Shift+A"
                :disabled="!canSelectMatching"
                :aria-describedby="blocked ? 'import-blocked' : undefined"
                @click="selectMatching"
            >
                Select all matching<KeyHint :keys="['⇧A']" />
            </button>
            <button
                type="button"
                class="btn btn-primary"
                data-test="import-selected"
                aria-keyshortcuts="I"
                :disabled="!canImportSelected"
                :aria-describedby="blocked ? 'import-blocked' : undefined"
                @click="importSelected"
            >
                Import selected<KeyHint :keys="['I']" />
            </button>
            <button
                type="button"
                class="btn"
                data-test="import-all"
                aria-keyshortcuts="Shift+I"
                :disabled="!canImportAll"
                :aria-describedby="blocked ? 'import-blocked' : undefined"
                @click="importAll"
            >
                Import all<KeyHint :keys="['⇧I']" />
            </button>
        </div>
    </div>
    <p
        v-if="blocked"
        id="import-blocked"
        class="import-blocked"
        role="status"
        data-test="import-blocked"
    >
        <AppIcon name="alert" />{{ blocked }}
    </p>
    <table class="ftable" :aria-busy="loading || undefined">
        <thead>
            <tr>
                <th scope="col" class="c-check"><span class="sr-only">Select</span></th>
                <th scope="col" class="c-release">Release</th>
                <th scope="col" class="c-state">State</th>
            </tr>
        </thead>
        <tbody v-if="loading">
            <tr v-for="index in SKELETON_ROWS" :key="index" class="frow">
                <td class="c-check" />
                <td class="c-release"><span class="skeleton" /></td>
                <td class="c-state"><span class="skeleton" /></td>
            </tr>
        </tbody>
        <tbody v-else ref="body">
            <ReleaseRow
                v-for="row in listed"
                :key="row.id"
                :row="row"
                :selectable="selectable(row)"
                :selected="selected.includes(row.id)"
                :current="current === row.id"
                :opened="opened === row.id"
                @select="event => select(row, event.shiftKey)"
                @name="named(row)"
            />
        </tbody>
    </table>
    <CollapsibleRoot v-if="refused.length > 0" class="group">
        <CollapsibleTrigger class="group-summary" data-test="not-importable"
            ><span class="group-chevron"><AppIcon name="chevron" /></span>Not importable
            ({{ refused.length }})</CollapsibleTrigger
        >
        <CollapsibleContent>
            <table class="ftable ftable-blocked">
                <tbody>
                    <ReleaseRow
                        v-for="row in refused"
                        :key="row.id"
                        :row="row"
                        :selectable="false"
                        :selected="false"
                        :current="false"
                        :opened="opened === row.id"
                        @name="named(row)"
                    />
                </tbody>
            </table>
        </CollapsibleContent>
    </CollapsibleRoot>
    <footer class="keyhints" aria-label="Keyboard shortcuts">
        <span><KeyHint :keys="['j', 'k']" />Move</span>
        <span><KeyHint :keys="['x']" />Select</span>
        <span><KeyHint :keys="['⇧X']" />Select range</span>
        <span><KeyHint :keys="['Enter']" />Open</span>
        <span><KeyHint :keys="['/']" />Filter</span>
        <span><KeyHint :keys="['Esc']" />Close</span>
    </footer>
</template>
