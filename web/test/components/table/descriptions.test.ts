import { describe, expect, it } from 'vitest'

import {
    importBlocked,
    shortReason,
    stateDescription,
} from '../../../src/components/table/descriptions'
import { releaseRow, tableRows } from '../../../src/components/table/rows'
import { component, folderRow, readyRelease, runView } from '../../support/views'

import type { ReleaseProgress } from '../../../src/api/events'
import type { FolderRow, ReleaseView } from '../../../src/api/generated/types.gen'
import type { TableRow } from '../../../src/components/table/rows'

function folder(state: FolderRow['state'], reason = ''): TableRow {
    const [row] = tableRows([folderRow('a', { state, reason })], null, [])
    if (!row) {
        throw new Error('a row was expected')
    }
    return row
}

function staged(stage: ReleaseProgress['stage'], release: ReleaseView): TableRow {
    return releaseRow(release, { id: release.id, stage, done: 0, total: 0 })
}

const DECODE = component('decode', 'justify', {
    label: 'Audio decoding',
    outcome: 'fail',
    detail: '01.flac: 51 damaged frames. 02.flac: 3 damaged frames.',
})
const FAILED = readyRelease('a', { section: 'failed', components: [DECODE] })
const REPLACING = readyRelease('a', {
    choice: { category: 'Jazz', genres: [], replace: true, include: true },
})

describe('stateDescription', () => {
    it.each([
        [
            'accepted',
            folder('accepted'),
            'Its cached plan passes every check, so an import imports it.',
        ],
        [
            'failed',
            folder('failed', 'decode failed'),
            'A check of its cached plan failed, so an import skips it: decode failed.',
        ],
        [
            'rejected',
            folder('rejected', 'it has no audio files'),
            'It is not a release: it has no audio files.',
        ],
        ['skipped without a reason', folder('skipped'), 'It cannot be planned.'],
        [
            'queued',
            releaseRow(readyRelease('a', { section: 'planning' }), null),
            'The release waits for its turn in the run.',
        ],
        [
            'scanning',
            staged('scanning', readyRelease()),
            "ClamAV scans the release's files for malware.",
        ],
        [
            'preparing',
            staged('planned', readyRelease('a', { section: 'planning' })),
            'The run prepares the album that the import creates.',
        ],
        [
            'ready',
            releaseRow(readyRelease(), null),
            'It passes every check; the import puts it in Steve Reich/Drumming.',
        ],
        [
            'ready and replacing',
            staged('planned', REPLACING),
            'It passes every check; the import puts it in Steve Reich/Drumming. It replaces Steve Reich - Drumming (1971, FLAC) in /music/Steve Reich/Drumming.',
        ],
        [
            'ready and left out',
            releaseRow(
                readyRelease('a', {
                    choice: { category: '', genres: [], replace: false, include: false },
                }),
                null,
            ),
            'It passes every check, and the review skips it in the import.',
        ],
        [
            'failed',
            releaseRow(FAILED, null),
            'Audio decoding failed: 01.flac: 51 damaged frames.',
        ],
        [
            'failed and overridden',
            releaseRow(
                readyRelease('a', {
                    section: 'failed',
                    reason: 'match failed',
                    components: [{ ...DECODE, overridden: true }],
                }),
                null,
            ),
            'Its plan is not accepted: match failed.',
        ],
        [
            'unidentified',
            releaseRow(readyRelease('a', { section: 'unidentified' }), null),
            'No release of the metadata sources fits it; a release ID or URL identifies it.',
        ],
        [
            'an error',
            { ...staged('error', readyRelease()), reason: 'disk full' },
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

describe('importBlocked', () => {
    it.each([
        ['planning', /while a run plans its releases/],
        ['reviewing', /while a run is in review/],
        ['applying', /while a run imports its releases/],
    ] as const)('says why a %s run blocks an import', (phase, text) => {
        expect(importBlocked(runView({ phase }))).toMatch(text)
    })

    it.each([null, runView({ phase: 'finished' })])(
        'blocks no import without an active run',
        run => {
            expect(importBlocked(run)).toBeNull()
        },
    )
})
