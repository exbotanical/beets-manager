import { describe, expect, it } from 'vitest'

import { shortReason, stateDescription } from '../../../src/components/table/descriptions'
import { jobRow, tableRows } from '../../../src/components/table/rows'
import {
    component,
    damaged,
    folderRow,
    jobSummary,
    readyRelease,
    stopped,
} from '../../support/views'

import type { JobState } from '../../../src/api/events'
import type {
    FolderRow,
    ReasonView,
    ReleaseView,
} from '../../../src/api/generated/types.gen'
import type { TableRow } from '../../../src/components/table/rows'

const DECODE_FAILED = stopped('decode', 'Audio decoding', damaged('01.flac', 51))

function folder(state: FolderRow['state'], reason: null | ReasonView = null): TableRow {
    const [row] = tableRows([folderRow('a', { state, reason })], [], new Map())
    if (!row) {
        throw new Error('a row was expected')
    }
    return row
}

function staged(
    state: JobState,
    release: ReleaseView,
    reason: null | ReasonView = null,
): TableRow {
    return jobRow(jobSummary(release, { state, reason }), null)
}

function reviewed(release: ReleaseView): TableRow {
    return jobRow(jobSummary(release), null)
}

const DECODE = component('decode', 'justify', {
    label: 'Audio decoding',
    outcome: 'fail',
    failure: damaged('01.flac', 51, 1),
})
const FAILED = readyRelease('a', {
    section: 'failed',
    reason: stopped('decode', 'Audio decoding', damaged('01.flac', 51, 1)),
    components: [DECODE],
})
const REPLACING = readyRelease('a', {
    choice: { category: 'Jazz', genres: [], replace: true },
})

describe('stateDescription', () => {
    it.each([
        [
            'accepted',
            folder('accepted'),
            'Its cached checks pass; queue it to review it.',
        ],
        [
            'failed',
            folder('failed', DECODE_FAILED),
            'A check of its cached plan failed, so its review shows the failure: Audio decoding: 51 damaged frames in 01.flac.',
        ],
        [
            'rejected',
            folder('rejected', { kind: 'no_audio' }),
            'It is not a release: It has no audio files.',
        ],
        ['skipped without a reason', folder('skipped'), 'It cannot be planned.'],
        [
            'queued',
            staged('queued', readyRelease('a', { section: 'planning' })),
            'The job waits for its turn to plan.',
        ],
        [
            'scanning',
            staged('scanning', readyRelease()),
            "ClamAV scans the release's files for malware.",
        ],
        [
            'preparing',
            staged('preparing', readyRelease('a', { section: 'planning' })),
            'The job prepares the album that the import creates.',
        ],
        [
            'waiting for the lock',
            staged('import_queued', readyRelease(), { kind: 'locked' }),
            "The job waits for its turn to import: Another beets-manager import has the library's lock.",
        ],
        [
            'ready',
            reviewed(readyRelease()),
            'It passes every check; importing it into the library puts it in Steve Reich/Drumming.',
        ],
        [
            'ready and replacing',
            reviewed(REPLACING),
            'It passes every check; importing it into the library puts it in Steve Reich/Drumming. It replaces Steve Reich - Drumming (1971, FLAC).',
        ],
        [
            'failed',
            reviewed(FAILED),
            'Audio decoding failed: 51 damaged frames in 01.flac, and 1 other file.',
        ],
        [
            'failed and overridden',
            reviewed(
                readyRelease('a', {
                    section: 'failed',
                    reason: stopped('match', 'Metadata match', { kind: 'no_candidates' }),
                    components: [{ ...DECODE, overridden: true }],
                }),
            ),
            'Metadata match failed: No candidates.',
        ],
        [
            'failed with no check that failed',
            reviewed(
                readyRelease('a', {
                    section: 'failed',
                    reason: {
                        kind: 'not_accepted',
                        stoppers: [
                            {
                                name: 'completeness',
                                label: 'Track completeness',
                                outcome: 'not_run',
                                failure: null,
                                blocked_by: null,
                            },
                        ],
                    },
                }),
            ),
            'Its plan is not accepted: Track completeness: Did not run.',
        ],
        [
            'unidentified',
            reviewed(readyRelease('a', { section: 'unidentified' })),
            'No release of the metadata sources fits it; a release ID or URL identifies it.',
        ],
        [
            'an error',
            staged('error', readyRelease(), { kind: 'error', message: 'disk full' }),
            'The release could not be planned or imported: Error: disk full.',
        ],
    ])('explains a row that is %s', (_name, row, text) => {
        expect(stateDescription(row)).toBe(text)
    })
})

describe('shortReason', () => {
    it.each([
        ['a. b.', 'a'],
        ['no period', 'no period'],
        ['3.5 kHz cutoff. more', '3.5 kHz cutoff'],
        ['x'.repeat(200), `${'x'.repeat(159)}…`],
        ['', ''],
    ])('cuts %j to %j', (reason, text) => {
        expect(shortReason(reason)).toBe(text)
    })

    it.each<[JobState, string]>([
        ['ready', 'It passes every check; its detail loads.'],
        ['unidentified', 'No release of the metadata sources fits it; its detail loads.'],
        ['failed', 'A check failed; its detail loads.'],
    ])(
        'describes a job that reached %s before its summary did by that state',
        (state, text) => {
            const row = staged(state, readyRelease('a', { section: 'planning' }))
            expect(stateDescription(row)).toBe(text)
        },
    )
})
