import type { ReleaseProgress } from '../../api/events'
import type { FolderRow, ReleaseView, RunView } from '../../api/generated/types.gen'

/** A row of the home table: a download folder, the run's release of it, or both. */
export interface TableRow {
    id: string
    name: string
    notUtf8: boolean
    rawName: null | string
    folderState: FolderRow['state'] | null
    reason: string
    release: null | ReleaseView
    progress: null | ReleaseProgress
}

/**
 * Import mode starts a run from the selected folders; review mode selects a run's
 * releases for a bulk change; locked mode, while a run plans or imports, selects
 * nothing.
 */
export type TableMode = 'import' | 'locked' | 'review'

/** What a row's state column shows: a label, and a percent or an indeterminate bar. */
export interface RowStatus {
    label: string
    percent: null | number
    indeterminate: boolean
}

const IMPORTABLE: ReadonlySet<string> = new Set([
    'accepted',
    'failed',
    'stale',
    'pending',
])
const NOT_IMPORTABLE: ReadonlySet<string> = new Set(['rejected', 'skipped'])
const REVIEWABLE: ReadonlySet<string> = new Set(['ready', 'unidentified', 'failed'])
const COUNTED_LABELS: Partial<Record<ReleaseProgress['stage'], string>> = {
    hashing: 'hashing',
    checking: 'checking',
    scanning: 'scanning for malware',
    importing: 'importing',
}

/**
 * Returns the folder rows in the server's order, each with the run's release of it
 * and its progress, then the run's releases that no folder row has. Without a run,
 * the rows have no progress: an ended run's progress names no current stage.
 */
export function tableRows(
    folders: FolderRow[],
    run: null | RunView,
    progress: ReleaseProgress[],
): TableRow[] {
    const releases = new Map((run?.releases ?? []).map(release => [release.id, release]))
    const stages = new Map(run === null ? [] : progress.map(row => [row.id, row]))
    const listed = new Set(folders.map(folder => folder.id))
    const rows: TableRow[] = folders.map(folder => {
        const release = releases.get(folder.id) ?? null
        return {
            id: folder.id,
            name: folder.name,
            notUtf8: folder.not_utf8,
            rawName: folder.raw_name,
            folderState: folder.state,
            reason: release && release.reason !== '' ? release.reason : folder.reason,
            release,
            progress: stages.get(folder.id) ?? null,
        }
    })
    for (const release of releases.values()) {
        if (!listed.has(release.id)) {
            rows.push(releaseRow(release, stages.get(release.id) ?? null))
        }
    }
    return rows
}

/** Returns the row of a run's release that no download folder lists. */
export function releaseRow(
    release: ReleaseView,
    progress: null | ReleaseProgress,
): TableRow {
    return {
        id: release.id,
        name: release.name,
        notUtf8: release.not_utf8,
        rawName: release.raw_name,
        folderState: null,
        reason: release.reason,
        release,
        progress,
    }
}

export function importable(row: TableRow): boolean {
    return row.folderState !== null && IMPORTABLE.has(row.folderState)
}

export function notImportable(row: TableRow): boolean {
    return row.folderState !== null && NOT_IMPORTABLE.has(row.folderState)
}

export function reviewable(row: TableRow): boolean {
    return row.release !== null && REVIEWABLE.has(row.release.section)
}

/** Returns the row's state: its run stage, its review section, or its folder state. */
export function rowStatus(row: TableRow): RowStatus {
    const { progress, release } = row
    if (progress === null) {
        if (release === null) {
            return status(row.folderState ?? '')
        }
        return status(release.section === 'planning' ? 'queued' : release.section)
    }
    const counted = COUNTED_LABELS[progress.stage]
    if (counted !== undefined) {
        const percent =
            progress.total > 0 ? Math.round((100 * progress.done) / progress.total) : null
        return { label: counted, percent, indeterminate: false }
    }
    if (progress.stage === 'looking_up') {
        return { label: 'looking up', percent: null, indeterminate: true }
    }
    if (progress.stage === 'planned') {
        const section = release?.section ?? 'planning'
        return status(section === 'planning' ? 'preparing' : section)
    }
    return status(progress.stage)
}

function status(label: string): RowStatus {
    return { label, percent: null, indeterminate: false }
}
