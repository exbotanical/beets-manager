import { describe, expect, it } from 'vitest'

import {
    cancellable,
    ended,
    importable,
    notImportable,
    reviewable,
    rowStatus,
    tableRows,
} from '../../../src/components/table/rows'
import { folderRow, jobSummary, readyRelease } from '../../support/views'

import type { JobProgress, JobState } from '../../../src/api/events'
import type { FolderState } from '../../../src/api/generated/types.gen'
import type { RowStatus, TableRow } from '../../../src/components/table/rows'

const NO_PROGRESS: ReadonlyMap<string, JobProgress> = new Map()

function rowOf(
    state: JobState,
    done = 0,
    total = 0,
    place: null | number = null,
): TableRow {
    const job = jobSummary(readyRelease('a'))
    const progress = new Map([[job.id, { id: job.id, state, place, done, total }]])
    const [row] = tableRows([folderRow('a')], [job], progress)
    if (!row) {
        throw new Error('a row was expected')
    }
    return row
}

function status(label: string, percent: null | number = null): RowStatus {
    return { label, percent, indeterminate: false, place: null, unknown: false }
}

describe('rowStatus', () => {
    it.each<[JobState, number, number, RowStatus]>([
        ['hashing', 1, 2, status('hashing', 50)],
        ['checking', 1, 3, status('checking', 33)],
        ['scanning', 2, 2, status('scanning for malware', 100)],
        ['scanning', 0, 0, status('scanning for malware')],
        ['looking_up', 0, 0, { ...status('looking up'), indeterminate: true }],
        ['preparing', 0, 0, status('preparing')],
        ['ready', 0, 0, status('ready')],
        ['importing', 1, 4, status('importing', 25)],
        ['imported', 3, 4, status('imported')],
        ['cancelled', 0, 0, status('cancelled')],
    ])('a job that is %s with %d of %d files', (state, done, total, expected) => {
        expect(rowStatus(rowOf(state, done, total))).toEqual(expected)
    })

    it.each<[JobState, string]>([
        ['queued', 'queued'],
        ['import_queued', 'waiting to import'],
    ])('a %s job shows its place in its lane', (state, label) => {
        expect(rowStatus(rowOf(state, 0, 0, 3))).toEqual({ ...status(label), place: 3 })
    })

    it('a job without progress shows the state of the queue view', () => {
        const job = jobSummary(readyRelease('a', { section: 'failed' }))
        const [row] = tableRows([folderRow('a')], [job], NO_PROGRESS)
        expect(row && rowStatus(row).label).toBe('failed')
    })

    it.each<[FolderState, string]>([
        ['accepted', 'checked'],
        ['pending', 'not checked'],
        ['stale', 'changed'],
        ['failed', 'check failed'],
        ['rejected', 'rejected'],
        ['skipped', 'skipped'],
    ])('a %s folder without a job shows the label %s', (state, label) => {
        const [row] = tableRows([folderRow('a', { state })], [], NO_PROGRESS)
        expect(row && rowStatus(row)).toEqual(status(label))
    })

    it.each<[FolderState, boolean]>([
        ['accepted', true],
        ['failed', true],
        ['rejected', false],
        ['skipped', false],
    ])("before the queue loads, a %s folder's state is unknown: %s", (state, unknown) => {
        const [row] = tableRows([folderRow('a', { state })], null, NO_PROGRESS)
        expect(row && [rowStatus(row).unknown, importable(row)]).toEqual([unknown, false])
    })
})

describe('tableRows', () => {
    it('pairs each folder with its latest job, and adds the live jobs of gone folders', () => {
        const earlier = jobSummary(readyRelease('b'), { id: 'old', state: 'cancelled' })
        const later = jobSummary(readyRelease('b'), { id: 'new' })
        const importing = jobSummary(readyRelease('y'), { state: 'importing' })
        const ended = [
            jobSummary(readyRelease('x'), { state: 'cancelled' }),
            jobSummary(readyRelease('z'), { state: 'imported' }),
        ]
        const rows = tableRows(
            [folderRow('a'), folderRow('b')],
            [earlier, later, importing, ...ended],
            NO_PROGRESS,
        )
        expect(rows.map(row => [row.id, row.folderState, row.job?.id ?? null])).toEqual([
            ['a', 'pending', null],
            ['b', 'pending', 'new'],
            ['y', null, importing.id],
        ])
    })

    it.each<[FolderState, boolean, boolean]>([
        ['rejected', false, true],
        ['skipped', false, true],
        ['accepted', true, false],
        ['stale', true, false],
    ])('a %s folder is importable: %s, not importable: %s', (state, yes, no) => {
        const [row] = tableRows([folderRow('a', { state })], [], NO_PROGRESS)
        expect(row && [importable(row), notImportable(row)]).toEqual([yes, no])
    })

    it.each<[JobState, boolean, boolean, boolean, boolean]>([
        ['queued', false, false, true, false],
        ['hashing', false, false, true, false],
        ['ready', false, true, true, false],
        ['failed', false, true, true, false],
        ['import_queued', false, false, true, false],
        ['importing', false, false, false, false],
        ['imported', true, false, false, true],
        ['cancelled', true, false, false, true],
    ])(
        'a folder whose job is %s is importable: %s, reviewable: %s, cancellable: %s, ended: %s',
        (state, canImport, canReview, canCancel, isEnded) => {
            const row = rowOf(state)
            expect([
                importable(row),
                reviewable(row),
                cancellable(row),
                ended(row),
            ]).toEqual([canImport, canReview, canCancel, isEnded])
        },
    )
})
