import { describe, expect, it } from 'vitest'

import { shortReason, stateDescription } from '../../../src/components/table/descriptions'
import { jobRow, tableRows } from '../../../src/components/table/rows'
import { component, folderRow, jobView, readyRelease } from '../../support/views'

import type { JobState } from '../../../src/api/events'
import type { FolderRow, ReleaseView } from '../../../src/api/generated/types.gen'
import type { TableRow } from '../../../src/components/table/rows'

function folder(state: FolderRow['state'], reason = ''): TableRow {
    const [row] = tableRows([folderRow('a', { state, reason })], [], new Map())
    if (!row) {
        throw new Error('a row was expected')
    }
    return row
}

function staged(state: JobState, release: ReleaseView, reason = ''): TableRow {
    return jobRow(jobView(release, { state, reason }), null)
}

function reviewed(release: ReleaseView): TableRow {
    return jobRow(jobView(release), null)
}

const DECODE = component('decode', 'justify', {
    label: 'Audio decoding',
    outcome: 'fail',
    detail: '01.flac: 51 damaged frames. 02.flac: 3 damaged frames.',
})
const FAILED = readyRelease('a', { section: 'failed', components: [DECODE] })
const REPLACING = readyRelease('a', {
    choice: { category: 'Jazz', genres: [], replace: true },
})

describe('stateDescription', () => {
    it.each([
        [
            'accepted',
            folder('accepted'),
            'Its cached plan passes every check, so once queued it is ready to review.',
        ],
        [
            'failed',
            folder('failed', 'decode failed'),
            'A check of its cached plan failed, so its review shows the failure: decode failed.',
        ],
        [
            'rejected',
            folder('rejected', 'it has no audio files'),
            'It is not a release: it has no audio files.',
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
            staged('import_queued', readyRelease(), 'the library is locked'),
            'The job waits for its turn to import: the library is locked.',
        ],
        [
            'ready',
            reviewed(readyRelease()),
            'It passes every check; importing it into the library puts it in Steve Reich/Drumming.',
        ],
        [
            'ready and replacing',
            reviewed(REPLACING),
            'It passes every check; importing it into the library puts it in Steve Reich/Drumming. It replaces Steve Reich - Drumming (1971, FLAC) in /music/Steve Reich/Drumming.',
        ],
        [
            'failed',
            reviewed(FAILED),
            'Audio decoding failed: 01.flac: 51 damaged frames.',
        ],
        [
            'failed and overridden',
            reviewed(
                readyRelease('a', {
                    section: 'failed',
                    reason: 'match failed',
                    components: [{ ...DECODE, overridden: true }],
                }),
            ),
            'Its plan is not accepted: match failed.',
        ],
        [
            'unidentified',
            reviewed(readyRelease('a', { section: 'unidentified' })),
            'No release of the metadata sources fits it; a release ID or URL identifies it.',
        ],
        [
            'an error',
            staged('error', readyRelease(), 'disk full'),
            'The release could not be planned or imported: disk full.',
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
})
