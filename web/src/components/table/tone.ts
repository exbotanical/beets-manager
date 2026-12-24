import { jobState } from './rows'

import type { JobState } from '../../api/events'
import type { FolderRow } from '../../api/generated/types.gen'
import type { TableRow } from './rows'

/** The colour role of a row's state: waiting, working, done, needing a look, or failed. */
export type Tone = 'active' | 'danger' | 'idle' | 'ok' | 'warn'

export const STATE_TONES = {
    queued: 'idle',
    hashing: 'active',
    checking: 'active',
    scanning: 'active',
    looking_up: 'active',
    preparing: 'active',
    ready: 'ok',
    unidentified: 'warn',
    failed: 'danger',
    import_queued: 'idle',
    importing: 'active',
    imported: 'ok',
    skipped: 'warn',
    error: 'danger',
    cancelled: 'idle',
} satisfies Record<JobState, Tone>

export const FOLDER_TONES = {
    accepted: 'ok',
    pending: 'idle',
    stale: 'warn',
    failed: 'danger',
    skipped: 'warn',
    rejected: 'idle',
} satisfies Record<FolderRow['state'], Tone>

/** Returns the tone of the state that `rowStatus` labels for the row. */
export function rowTone(row: TableRow): Tone {
    const state = jobState(row)
    if (state !== null) {
        return STATE_TONES[state]
    }
    return row.folderState === null ? 'idle' : FOLDER_TONES[row.folderState]
}
