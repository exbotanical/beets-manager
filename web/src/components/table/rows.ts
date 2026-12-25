import type { JobProgress, JobState } from '../../api/events'
import type { FolderRow, JobView, ReasonView } from '../../api/generated/types.gen'

/** A row of the home table: a download folder, its latest job, or both. */
export interface TableRow {
    id: string
    name: string
    notUtf8: boolean
    rawName: null | string
    folderState: FolderRow['state'] | null
    reason: null | ReasonView
    job: JobView | null
    progress: JobProgress | null
}

/**
 * What a row's state column shows: a label, a percent or an indeterminate bar, and
 * the job's place in its lane.
 */
export interface RowStatus {
    label: string
    percent: null | number
    indeterminate: boolean
    place: null | number
}

const IMPORTABLE: ReadonlySet<string> = new Set([
    'accepted',
    'failed',
    'stale',
    'pending',
])
const NOT_IMPORTABLE: ReadonlySet<string> = new Set(['rejected', 'skipped'])
export const REVIEW_STATES: ReadonlySet<JobState> = new Set([
    'ready',
    'unidentified',
    'failed',
])
export const ENDED_STATES: ReadonlySet<JobState> = new Set([
    'imported',
    'skipped',
    'error',
    'cancelled',
])
const COUNTED: ReadonlySet<JobState> = new Set([
    'hashing',
    'checking',
    'scanning',
    'importing',
])
export const STATE_LABELS: Readonly<Record<JobState, string>> = {
    queued: 'queued',
    hashing: 'hashing',
    checking: 'checking',
    scanning: 'scanning for malware',
    looking_up: 'looking up',
    preparing: 'preparing',
    ready: 'ready',
    unidentified: 'unidentified',
    failed: 'failed',
    import_queued: 'waiting to import',
    importing: 'importing',
    imported: 'imported',
    skipped: 'skipped',
    error: 'error',
    cancelled: 'cancelled',
}

/**
 * Returns the folder rows in the server's order, each with its latest job and that
 * job's progress, then the rows of the jobs whose folder the list no longer has.
 */
export function tableRows(
    folders: FolderRow[],
    jobs: JobView[],
    progress: ReadonlyMap<string, JobProgress>,
): TableRow[] {
    const latest = new Map(jobs.map(job => [job.release.id, job]))
    const listed = new Set(folders.map(folder => folder.id))
    const rows: TableRow[] = folders.map(folder => {
        const job = latest.get(folder.id) ?? null
        return {
            id: folder.id,
            name: folder.name,
            notUtf8: folder.not_utf8,
            rawName: folder.raw_name,
            folderState: folder.state,
            reason: job === null ? folder.reason : jobReason(job),
            job,
            progress: job === null ? null : (progress.get(job.id) ?? null),
        }
    })
    // A job whose folder is gone keeps its row only while it is live.
    for (const job of latest.values()) {
        const row = jobRow(job, progress.get(job.id) ?? null)
        if (!listed.has(job.release.id) && live(row)) {
            rows.push(row)
        }
    }
    return rows
}

/** Returns the row of a job whose folder the list does not have. */
export function jobRow(job: JobView, progress: JobProgress | null): TableRow {
    const { release } = job
    return {
        id: release.id,
        name: release.name,
        notUtf8: release.not_utf8,
        rawName: release.raw_name,
        folderState: null,
        reason: jobReason(job),
        job,
        progress,
    }
}

/** Returns the state of the row's job, as its latest progress names it. */
export function jobState(row: TableRow): JobState | null {
    return row.progress?.state ?? row.job?.state ?? null
}

/** Returns whether the row's job has not ended. */
export function live(row: TableRow): boolean {
    const state = jobState(row)
    return state !== null && !ENDED_STATES.has(state)
}

/** Returns whether the row's folder can be queued: listed as importable, no live job. */
export function importable(row: TableRow): boolean {
    return row.folderState !== null && IMPORTABLE.has(row.folderState) && !live(row)
}

export function notImportable(row: TableRow): boolean {
    return row.folderState !== null && NOT_IMPORTABLE.has(row.folderState)
}

/** Returns whether the row's job is in a review section. */
export function reviewable(row: TableRow): boolean {
    const state = jobState(row)
    return state !== null && REVIEW_STATES.has(state)
}

/** Returns whether the row's job is ready to import. */
export function ready(row: TableRow): boolean {
    return jobState(row) === 'ready'
}

/** Returns whether the row's job can be cancelled: it has not begun importing. */
export function cancellable(row: TableRow): boolean {
    return live(row) && jobState(row) !== 'importing'
}

/** Returns whether the row's job has ended. */
export function ended(row: TableRow): boolean {
    const state = jobState(row)
    return state !== null && ENDED_STATES.has(state)
}

/** Returns the row's state: its job's, with its progress or place, or its folder's. */
export function rowStatus(row: TableRow): RowStatus {
    const state = jobState(row)
    if (state === null) {
        return {
            label: row.folderState ?? '',
            percent: null,
            indeterminate: false,
            place: null,
        }
    }
    const done = row.progress?.done ?? row.job?.done ?? 0
    const total = row.progress?.total ?? row.job?.total ?? 0
    const place = row.progress?.place ?? row.job?.place ?? null
    return {
        label: STATE_LABELS[state],
        percent:
            COUNTED.has(state) && total > 0 ? Math.round((100 * done) / total) : null,
        indeterminate: state === 'looking_up',
        place,
    }
}

// A job says why it waits or ended; in review, its release says why it is not ready.
function jobReason(job: JobView): null | ReasonView {
    if (job.reason !== null) {
        return job.reason
    }
    return REVIEW_STATES.has(job.state) ? job.release.reason : null
}
