import type { ReleaseStage } from '../../api/events'
import type { FolderRow, ReleaseView } from '../../api/generated/types.gen'
import type { TableRow } from './rows'

/** The colour role of a row's state: waiting, working, done, needing a look, or failed. */
export type Tone = 'active' | 'danger' | 'idle' | 'ok' | 'warn'

export const STAGE_TONES = {
    queued: 'idle',
    hashing: 'active',
    checking: 'active',
    scanning: 'active',
    looking_up: 'active',
    preparing: 'active',
    planned: 'ok',
    importing: 'active',
    imported: 'ok',
    skipped: 'warn',
    error: 'danger',
} satisfies Record<ReleaseStage, Tone>

export const SECTION_TONES = {
    planning: 'active',
    ready: 'ok',
    unidentified: 'warn',
    failed: 'danger',
} satisfies Record<ReleaseView['section'], Tone>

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
    const { progress, release } = row
    if (progress === null) {
        if (release === null) {
            return row.folderState === null ? 'idle' : FOLDER_TONES[row.folderState]
        }
        return release.section === 'planning'
            ? STAGE_TONES.queued
            : SECTION_TONES[release.section]
    }
    return progress.stage === 'planned' && release !== null
        ? SECTION_TONES[release.section]
        : STAGE_TONES[progress.stage]
}
