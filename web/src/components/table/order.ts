import { jobState } from './rows'

import type { JobState } from '../../api/events'
import type { FolderRow } from '../../api/generated/types.gen'
import type { TableRow } from './rows'

/** A column that the table sorts by, and its direction. */
export interface SortOrder {
    column: 'name' | 'state'
    direction: 'ascending' | 'descending'
}

// The order of the job states when the table sorts by state: the releases that wait
// for review first, then the work in progress from the latest stage back, then the
// ended jobs.
const JOB_ORDER: readonly JobState[] = [
    'ready',
    'unidentified',
    'failed',
    'import_queued',
    'importing',
    'preparing',
    'looking_up',
    'scanning',
    'checking',
    'hashing',
    'queued',
    'imported',
    'skipped',
    'error',
    'cancelled',
]
// Folders without a job follow every job, in the order of what queueing them does.
const FOLDER_ORDER: readonly FolderRow['state'][] = [
    'accepted',
    'stale',
    'pending',
    'failed',
    'rejected',
    'skipped',
]

const names = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' })

/** Returns the rank of the row's state in the state order; a lower rank sorts first. */
export function stateRank(row: TableRow): number {
    const state = jobState(row)
    if (state !== null) {
        return JOB_ORDER.indexOf(state)
    }
    const folder = row.folderState === null ? -1 : FOLDER_ORDER.indexOf(row.folderState)
    return JOB_ORDER.length + (folder === -1 ? FOLDER_ORDER.length : folder)
}

/**
 * Returns `rows` in `order`: by name, ignoring case and reading numbers as numbers,
 * or by state rank and then by name. Without an order, the rows keep theirs.
 */
export function sortedRows(
    rows: readonly TableRow[],
    order: null | SortOrder,
): TableRow[] {
    if (order === null) {
        return [...rows]
    }
    const sign = order.direction === 'ascending' ? 1 : -1
    return [...rows].sort((left, right) => {
        const byState = order.column === 'state' ? stateRank(left) - stateRank(right) : 0
        return sign * (byState === 0 ? names.compare(left.name, right.name) : byState)
    })
}

/** Returns the order after a click on the header of `column`: ascending, descending, none. */
export function nextOrder(
    order: null | SortOrder,
    column: SortOrder['column'],
): null | SortOrder {
    if (order?.column !== column) {
        return { column, direction: 'ascending' }
    }
    return order.direction === 'ascending' ? { column, direction: 'descending' } : null
}
