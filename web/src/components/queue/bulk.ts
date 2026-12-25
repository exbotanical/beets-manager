import type {
    BatchRequest,
    ComponentView,
    JobDetail,
} from '../../api/generated/types.gen'

/** How many of the selected releases have a value: all, some, or none of them. */
export type TriState = 'all' | 'none' | 'some'

const CHECKED: Readonly<Record<TriState, 'indeterminate' | boolean>> = {
    all: true,
    some: 'indeterminate',
    none: false,
}

/** Returns the state of the checkbox of a value that `state` of the releases have. */
export function checkedOf(state: TriState): 'indeterminate' | boolean {
    return CHECKED[state]
}

/** A value of the selected releases, and how many of them have it. */
export interface Tally {
    value: string
    count: number
    total: number
    state: TriState
}

/** The category of the selected releases: the one they share, or how many they have. */
export interface CategorySummary {
    shared: null | string
    distinct: number
}

/** The jobs whose failure of one check an override accepts, and those it cannot. */
export interface OverrideGroup {
    check: string
    label: string
    control: ComponentView['control']
    jobs: JobDetail[]
    total: number
    suggestion: string
}

/** The edits of the bulk editor that Apply sends; null and empty change nothing. */
export interface BulkEdits {
    category: null | string
    // The genres that each release gets after its own, in this order.
    added: readonly string[]
    removed: readonly string[]
    replace: boolean | null
    // The justification of each check that is overridden, by check.
    overrides: Readonly<Record<string, string>>
}

export const NO_EDITS: BulkEdits = {
    category: null,
    added: [],
    removed: [],
    replace: null,
    overrides: {},
}

/** Returns whether `count` of `total` releases is all, some, or none of them. */
export function triState(count: number, total: number): TriState {
    if (count === 0) {
        return 'none'
    }
    return count === total ? 'all' : 'some'
}

/** Returns the jobs whose choice the editor changes: those that have one. */
export function chosenJobs(jobs: readonly JobDetail[]): JobDetail[] {
    return jobs.filter(job => job.release.choice !== null)
}

/** Returns each genre of the chosen releases, in first-seen order, with its count. */
export function genreTallies(jobs: readonly JobDetail[]): Tally[] {
    const chosen = chosenJobs(jobs)
    const counts = new Map<string, number>()
    for (const job of chosen) {
        for (const genre of new Set(job.release.choice?.genres ?? [])) {
            counts.set(genre, (counts.get(genre) ?? 0) + 1)
        }
    }
    return [...counts].map(([value, count]) => tally(value, count, chosen.length))
}

/** Returns the category that every chosen release has, or the count of categories. */
export function categorySummary(jobs: readonly JobDetail[]): CategorySummary {
    const categories = new Set(
        chosenJobs(jobs).map(job => job.release.choice?.category ?? ''),
    )
    const [only] = categories
    return categories.size === 1 && only !== undefined
        ? { shared: only, distinct: 1 }
        : { shared: null, distinct: categories.size }
}

/** Returns how many chosen releases replace the album that they can replace. */
export function replaceTally(jobs: readonly JobDetail[]): Tally {
    const applicable = chosenJobs(jobs).filter(job =>
        Boolean(job.release.preview?.replacement),
    )
    const count = applicable.filter(job => job.release.choice?.replace === true).length
    return tally('replace', count, applicable.length)
}

/** Returns, by check, the jobs whose failure of it no override accepts yet. */
export function overrideGroups(jobs: readonly JobDetail[]): OverrideGroup[] {
    const groups = new Map<string, OverrideGroup>()
    for (const job of jobs) {
        for (const component of job.release.components) {
            if (component.outcome !== 'fail' || component.overridden) {
                continue
            }
            const group = groups.get(component.name) ?? {
                check: component.name,
                label: component.label,
                control: component.control,
                jobs: [],
                total: jobs.length,
                suggestion: component.suggestion ?? '',
            }
            group.jobs.push(job)
            groups.set(component.name, group)
        }
    }
    return [...groups.values()]
}

/** Returns the state that a tally shows once `edits` apply. */
export function editedState(item: Tally, edits: BulkEdits): TriState {
    if (edits.added.includes(item.value)) {
        return 'all'
    }
    return edits.removed.includes(item.value) ? 'none' : item.state
}

/** Returns the edits after a click on a genre: all removes it, some or none adds it. */
export function toggleGenre(edits: BulkEdits, item: Tally): BulkEdits {
    const added = edits.added.filter(genre => genre !== item.value)
    const removed = edits.removed.filter(genre => genre !== item.value)
    if (added.length < edits.added.length || removed.length < edits.removed.length) {
        return { ...edits, added, removed }
    }
    return item.state === 'all'
        ? { ...edits, removed: [...removed, item.value] }
        : { ...edits, added: [...added, item.value] }
}

/** Returns the value of a flag after a click: an edit undoes, all clears, else sets. */
export function toggledFlag(edit: boolean | null, item: Tally): boolean | null {
    return edit === null ? item.state !== 'all' : null
}

/** Returns the state that a flag shows once its edit applies. */
export function flagState(edit: boolean | null, item: Tally): TriState {
    if (edit === null) {
        return item.state
    }
    return edit ? 'all' : 'none'
}

/** Returns one line per pending edit, as "Category → Folk on 23 releases". */
export function pendingChanges(edits: BulkEdits, jobs: readonly JobDetail[]): string[] {
    const chosen = chosenJobs(jobs)
    const genres = new Map(genreTallies(jobs).map(item => [item.value, item]))
    const groups = new Map(overrideGroups(jobs).map(group => [group.check, group]))
    const lines: string[] = []
    if (edits.category !== null) {
        lines.push(`Category → ${edits.category} on ${count(chosen.length)}`)
    }
    for (const genre of edits.added) {
        const lacking = chosen.length - (genres.get(genre)?.count ?? 0)
        lines.push(`Add ${genre} to ${count(lacking)}`)
    }
    for (const genre of edits.removed) {
        lines.push(`Remove ${genre} from ${count(genres.get(genre)?.count ?? 0)}`)
    }
    if (edits.replace !== null) {
        const replacing = replaceTally(jobs).total
        lines.push(
            `${edits.replace ? 'Replace' : 'Keep'} the library album of ${count(replacing)}`,
        )
    }
    for (const check of Object.keys(edits.overrides)) {
        const group = groups.get(check)
        if (group) {
            lines.push(`Override ${group.label} on ${count(group.jobs.length)}`)
        }
    }
    return lines
}

/** Returns the one batch that applies `edits`, or null when they change nothing. */
export function batchRequest(
    edits: BulkEdits,
    jobs: readonly JobDetail[],
): BatchRequest | null {
    const groups = new Map(overrideGroups(jobs).map(group => [group.check, group]))
    const overrides = Object.entries(edits.overrides).flatMap(
        ([check, justification]) => {
            const group = groups.get(check)
            return group
                ? [
                      {
                          check,
                          enabled: true,
                          justification: group.control === 'justify' ? justification : '',
                          jobs: group.jobs.map(job => job.id),
                      },
                  ]
                : []
        },
    )
    const changesChoice =
        edits.category !== null ||
        edits.added.length > 0 ||
        edits.removed.length > 0 ||
        edits.replace !== null
    if (!changesChoice && overrides.length === 0) {
        return null
    }
    return {
        jobs: changesChoice ? chosenJobs(jobs).map(job => job.id) : [],
        overrides,
        category: edits.category,
        add_genres: [...edits.added],
        remove_genres: [...edits.removed],
        replace: edits.replace,
    }
}

function tally(value: string, count: number, total: number): Tally {
    return { value, count, total, state: triState(count, total) }
}

function count(releases: number): string {
    return releases === 1 ? '1 release' : `${String(releases)} releases`
}
