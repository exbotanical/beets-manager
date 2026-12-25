import { describe, expect, it } from 'vitest'

import { tableRows } from '../../../src/components/table/rows'
import { rowTone } from '../../../src/components/table/tone'
import { folderRow, jobSummary, readyRelease } from '../../support/views'

import type { JobState } from '../../../src/api/events'
import type { FolderState } from '../../../src/api/generated/types.gen'
import type { Tone } from '../../../src/components/table/tone'

function toneOf(state: FolderState, job: JobState | null): Tone {
    const jobs = job === null ? [] : [jobSummary(readyRelease('a'), { state: job })]
    const [row] = tableRows([folderRow('a', { state })], jobs, new Map())
    if (!row) {
        throw new Error('a row was expected')
    }
    return rowTone(row)
}

describe('rowTone', () => {
    it.each<[FolderState, JobState | null, Tone]>([
        ['accepted', null, 'ok'],
        ['stale', null, 'warn'],
        ['pending', 'queued', 'idle'],
        ['pending', 'hashing', 'active'],
        ['pending', 'preparing', 'active'],
        ['pending', 'failed', 'danger'],
        ['pending', 'import_queued', 'idle'],
        ['pending', 'importing', 'active'],
        ['pending', 'error', 'danger'],
        ['pending', 'unidentified', 'warn'],
        ['pending', 'cancelled', 'idle'],
    ])('a %s folder whose job is %s is %s', (state, job, tone) => {
        expect(toneOf(state, job)).toBe(tone)
    })
})
