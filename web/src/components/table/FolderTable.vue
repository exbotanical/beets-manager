<script setup lang="ts">
import {
    CollapsibleContent,
    CollapsibleRoot,
    CollapsibleTrigger,
    PaginationNext,
    PaginationPrev,
    PaginationRoot,
    ToolbarRoot,
} from 'reka-ui'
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
import ActionButton from '../common/ActionButton.vue'
import AppCheckbox from '../common/AppCheckbox.vue'
import AppIcon from '../common/AppIcon.vue'
import IconButton from '../common/IconButton.vue'
import KeyHint from '../common/KeyHint.vue'

import { nextOrder, sortedRows } from './order'
import ReleaseRow from './ReleaseRow.vue'
import { cancellable, ended, importable, notImportable, reviewable } from './rows'
import { ranged, toggled } from './selection'

import type { Shortcut } from '../../lib/keys/shortcuts'
import type { SortOrder } from './order'
import type { TableRow } from './rows'

const props = withDefaults(
    defineProps<{
        rows: TableRow[]
        loading?: boolean
        // Whether the queue has loaded; until it has, no folder can be queued.
        queueLoaded?: boolean
        // The row whose detail is open beside the table.
        opened?: null | string
        // Whether a command of the queue is sent; the queue's commands wait for it.
        busy?: boolean
    }>(),
    { loading: false, queueLoaded: true, opened: null, busy: false },
)
// Each event names folders by their IDs; the queue's events name the rows' jobs.
const emit = defineEmits<{
    import: [ids: string[]]
    review: [rows: TableRow[]]
    cancel: [rows: TableRow[]]
    cancelAll: []
    clear: []
    open: [id: string]
    close: []
}>()
const selected = defineModel<string[]>('selected', { default: () => [] })
// The column and direction of the sort; null keeps the order of `rows`.
const order = defineModel<null | SortOrder>('order', { default: null })

const SKELETON_ROWS = 6
const QUEUE_LOADING = 'The queue is loading; a folder can be queued once it has loaded.'
const SENDING = 'A command of the queue is being sent.'
const PAGE_SIZE = 50
// Enter on these activates them, so it opens no detail.
const ACTIVATED_BY_ENTER = 'a, button, summary, [role=button]'

const filter = ref('')
const page = ref(0)
const anchor = ref<null | string>(null)
const current = ref<null | string>(null)
const filterInput = useTemplateRef<HTMLInputElement>('filter-input')
const body = useTemplateRef<HTMLTableSectionElement>('body')

const matching = computed(() => {
    const text = filter.value.toLowerCase()
    return props.rows.filter(row => row.name.toLowerCase().includes(text))
})
const listed = computed(() =>
    sortedRows(
        matching.value.filter(row => !notImportable(row)),
        order.value,
    ),
)
const refused = computed(() =>
    sortedRows(
        matching.value.filter(row => notImportable(row)),
        order.value,
    ),
)
const pages = computed(() => Math.max(1, Math.ceil(listed.value.length / PAGE_SIZE)))
const paged = computed(() =>
    listed.value.slice(page.value * PAGE_SIZE, (page.value + 1) * PAGE_SIZE),
)
const pageSummary = computed(() => {
    const count = listed.value.length
    const first = count === 0 ? 0 : page.value * PAGE_SIZE + 1
    const last = Math.min(count, (page.value + 1) * PAGE_SIZE)
    return `${String(first)}–${String(last)} of ${String(count)}`
})
// A new filter or sort starts on the first page; a page that no longer exists, on the last.
watch([filter, order], () => {
    page.value = 0
})
watch(pages, count => {
    page.value = Math.min(page.value, count - 1)
})
const importableRows = computed(() => props.rows.filter(row => importable(row)))
const currentRow = computed(() => listed.value.find(row => row.id === current.value))
// The opened row is the current one, so j and k step from it.
watch(
    () => props.opened,
    opened => {
        if (opened !== null) {
            current.value = opened
            showPageOf(opened)
        }
    },
)
const chosen = computed(() => props.rows.filter(row => selected.value.includes(row.id)))
const canImportSelected = computed(
    () => !props.busy && chosen.value.some(row => importable(row)),
)
const canImportAll = computed(() => !props.busy && importableRows.value.length > 0)
const canReviewSelected = computed(() => chosen.value.some(row => reviewable(row)))
const canCancelSelected = computed(
    () => !props.busy && chosen.value.some(row => cancellable(row)),
)
const canCancelAll = computed(
    () => !props.busy && props.rows.some(row => cancellable(row)),
)
const canClear = computed(() => !props.busy && props.rows.some(row => ended(row)))
// The rows that the header checkbox selects: those that match the filter.
const matchingIds = computed(() =>
    listed.value.filter(row => selectable(row)).map(row => row.id),
)
const matchingSelected = computed(
    () => matchingIds.value.filter(id => selected.value.includes(id)).length,
)
const allMatchingSelected = computed(
    () =>
        matchingIds.value.length > 0 &&
        matchingSelected.value === matchingIds.value.length,
)
// The header checkbox: checked when every matching row is selected, mixed for some.
const headerState = computed(() => {
    if (allMatchingSelected.value) {
        return true
    }
    return matchingSelected.value > 0 ? 'indeterminate' : false
})

/** Turns to the page that lists the row `id`, if the table lists it. */
function showPageOf(id: string): void {
    const index = listed.value.findIndex(row => row.id === id)
    if (index !== -1) {
        page.value = Math.floor(index / PAGE_SIZE)
    }
}

function sortBy(column: SortOrder['column']): void {
    order.value = nextOrder(order.value, column)
}

function ariaSort(column: SortOrder['column']): 'ascending' | 'descending' | 'none' {
    return order.value?.column === column ? order.value.direction : 'none'
}

// Every row of the table is selectable, whatever its job does.
function selectable(row: TableRow): boolean {
    return !notImportable(row)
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
    selected.value = matchingIds.value
}

// Selects every matching row, or clears them once all of them are selected.
function toggleMatching(): void {
    if (allMatchingSelected.value) {
        const matching = new Set(matchingIds.value)
        selected.value = selected.value.filter(id => !matching.has(id))
    } else {
        selectMatching()
    }
}

function importSelected(): void {
    emit(
        'import',
        chosen.value.filter(row => importable(row)).map(row => row.id),
    )
}

function reviewSelected(): void {
    emit(
        'review',
        chosen.value.filter(row => reviewable(row)),
    )
}

function cancelSelected(): void {
    emit(
        'cancel',
        chosen.value.filter(row => cancellable(row)),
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
    showPageOf(next)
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
            return runIf(matchingIds.value.length > 0, toggleMatching)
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
        <ToolbarRoot class="toolbar-actions" aria-label="Queue actions">
            <div class="toolbar-group" role="group" aria-label="Queue">
                <ActionButton
                    toolbar
                    test="import-selected"
                    primary
                    shortcut="I"
                    :keys="['I']"
                    :enabled="canImportSelected"
                    :reason="
                        busy
                            ? SENDING
                            : queueLoaded
                              ? 'Select a folder that has no job in the queue to queue it.'
                              : QUEUE_LOADING
                    "
                    @act="importSelected"
                >
                    Queue selected
                </ActionButton>
                <IconButton
                    toolbar
                    test="import-all"
                    icon="queue"
                    label="Queue all"
                    shortcut="Shift+I"
                    :keys="['⇧I']"
                    :enabled="canImportAll"
                    :reason="
                        busy
                            ? SENDING
                            : queueLoaded
                              ? 'Every folder that can be queued has a job in the queue.'
                              : QUEUE_LOADING
                    "
                    @act="importAll"
                />
            </div>
            <div class="toolbar-group" role="group" aria-label="Review">
                <ActionButton
                    toolbar
                    test="review-selected"
                    :enabled="canReviewSelected"
                    reason="Select a release that is ready, unidentified, or failed to review it."
                    @act="reviewSelected"
                >
                    Review selected
                </ActionButton>
            </div>
            <div class="toolbar-group" role="group" aria-label="Cancel">
                <IconButton
                    toolbar
                    test="cancel-selected"
                    icon="cancel"
                    label="Cancel selected"
                    :enabled="canCancelSelected"
                    :reason="
                        busy
                            ? SENDING
                            : 'Select a job that has not begun importing to cancel it.'
                    "
                    @act="cancelSelected"
                />
                <IconButton
                    toolbar
                    test="cancel-all"
                    icon="cancel-all"
                    label="Cancel all"
                    :enabled="canCancelAll"
                    :reason="busy ? SENDING : 'No job waits, plans, or is in review.'"
                    @act="emit('cancelAll')"
                />
            </div>
            <div class="toolbar-group" role="group" aria-label="Clear">
                <IconButton
                    toolbar
                    test="clear-finished"
                    icon="clear"
                    label="Clear finished"
                    :enabled="canClear"
                    :reason="busy ? SENDING : 'No job has ended.'"
                    @act="emit('clear')"
                />
            </div>
        </ToolbarRoot>
    </div>
    <table class="ftable" :aria-busy="loading || undefined">
        <thead>
            <tr>
                <th scope="col" class="c-check">
                    <AppCheckbox
                        data-test="select-matching"
                        aria-label="Select all matching rows"
                        aria-keyshortcuts="Shift+A"
                        :title="
                            matchingIds.length === 0
                                ? 'No row that matches the filter can be selected.'
                                : 'Select all matching rows (Shift+A)'
                        "
                        :checked="headerState"
                        :disabled="matchingIds.length === 0"
                        @toggle="toggleMatching"
                    />
                </th>
                <th scope="col" class="c-release" :aria-sort="ariaSort('name')">
                    <button
                        type="button"
                        class="sort"
                        data-test="sort-name"
                        @click="sortBy('name')"
                    >
                        Release<AppIcon
                            class="sort-icon"
                            :name="order?.column === 'name' ? 'chevron' : 'sort'"
                            :data-direction="ariaSort('name')"
                        />
                    </button>
                </th>
                <th scope="col" class="c-state" :aria-sort="ariaSort('state')">
                    <button
                        type="button"
                        class="sort"
                        data-test="sort-state"
                        @click="sortBy('state')"
                    >
                        State<AppIcon
                            class="sort-icon"
                            :name="order?.column === 'state' ? 'chevron' : 'sort'"
                            :data-direction="ariaSort('state')"
                        />
                    </button>
                </th>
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
                v-for="row in paged"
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
    <PaginationRoot
        class="pager"
        aria-label="Pages of the table"
        data-test="pager"
        :page="page + 1"
        :total="listed.length"
        :items-per-page="PAGE_SIZE"
        @update:page="next => (page = next - 1)"
    >
        <PaginationPrev class="btn btn-quiet" data-test="page-previous"
            ><AppIcon name="arrow-left" />Previous</PaginationPrev
        >
        <span class="pager-status" aria-live="polite" data-test="page-status"
            >{{ pageSummary }} · page {{ page + 1 }} of {{ pages }}</span
        >
        <PaginationNext class="btn btn-quiet" data-test="page-next"
            >Next<AppIcon name="arrow"
        /></PaginationNext>
    </PaginationRoot>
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
