import type { JobProgress, JobState } from '../../api/events'
import type { FolderRow, JobSummary, ReasonView } from '../../api/generated/types.gen'

/** A row of the home table: a download folder, its latest job, or both. */
export interface TableRow {
    id: string
    name: string
    notUtf8: boolean
    rawName: null | string
    folderState: FolderRow['state'] | null
    reason: null | ReasonView
    job: JobSummary | null
    progress: JobProgress | null
    // Whether the queue has loaded, so that `job` is the folder's latest job.
    queueKnown: boolean
}

/**
 * What a row's state column shows: a label, a percent or an indeterminate bar, and
 * the job's place in its lane; or, while the queue loads, that the state is unknown.
 */
export interface RowStatus {
    label: string
    percent: null | number
    indeterminate: boolean
    place: null | number
    unknown: boolean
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
// The label of each state of a folder without a job; the API names them otherwise.
export const FOLDER_LABELS: Readonly<Record<FolderRow['state'], string>> = {
    accepted: 'checked',
    pending: 'not checked',
    stale: 'changed',
    failed: 'check failed',
    rejected: 'rejected',
    skipped: 'skipped',
}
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
 * `jobs` is null until the queue loads.
 */
export function tableRows(
    folders: FolderRow[],
    jobs: JobSummary[] | null,
    progress: ReadonlyMap<string, JobProgress>,
): TableRow[] {
    const latest = new Map((jobs ?? []).map(job => [job.folder, job]))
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
            queueKnown: jobs !== null,
        }
    })
    // A job whose folder is gone keeps its row only while it is live.
    for (const job of latest.values()) {
        const row = jobRow(job, progress.get(job.id) ?? null)
        if (!listed.has(job.folder) && live(row)) {
            rows.push(row)
        }
    }
    return rows
}

/** Returns the row of a job whose folder the list does not have. */
export function jobRow(job: JobSummary, progress: JobProgress | null): TableRow {
    return {
        id: job.folder,
        name: job.name,
        notUtf8: job.not_utf8,
        rawName: job.raw_name,
        folderState: null,
        reason: jobReason(job),
        job,
        progress,
        queueKnown: true,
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

/**
 * Returns whether the row's folder can be queued: listed as importable, with no live
 * job once the queue has loaded.
 */
export function importable(row: TableRow): boolean {
    return row.queueKnown && awaitsJob(row) && !live(row)
}

/** Returns whether the row's folder is listed as one that can have a job. */
function awaitsJob(row: TableRow): boolean {
    return row.folderState !== null && IMPORTABLE.has(row.folderState)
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

/**
 * Returns the row's state: its job's, with its progress or place, or its folder's.
 * A folder that can have a job has an unknown state until the queue loads.
 */
export function rowStatus(row: TableRow): RowStatus {
    const state = jobState(row)
    if (state === null) {
        return {
            label: row.folderState === null ? '' : FOLDER_LABELS[row.folderState],
            percent: null,
            indeterminate: false,
            place: null,
            unknown: !row.queueKnown && awaitsJob(row),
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
        unknown: false,
    }
}

// A job says why it waits or ended; in review, its release says why it is not ready.
function jobReason(job: JobSummary): null | ReasonView {
    if (job.reason !== null) {
        return job.reason
    }
    return REVIEW_STATES.has(job.state) ? job.release_reason : null
}
