import { describe, expect, it } from 'vitest'

import {
    importable,
    notImportable,
    rowStatus,
    tableRows,
} from '../../../src/components/table/rows'
import { folderRow, readyRelease, runView } from '../../support/views'

import type { ReleaseProgress, ReleaseStage } from '../../../src/api/events'
import type { FolderState, Section } from '../../../src/api/generated/types.gen'
import type { RowStatus } from '../../../src/components/table/rows'

function statusOf(section: Section, stage: ReleaseStage, done = 0, total = 0): RowStatus {
    const progress: ReleaseProgress = { id: 'a', stage, done, total }
    const run = runView({ releases: [readyRelease('a', { section })] })
    const [row] = tableRows([folderRow('a')], run, [progress])
    if (!row) {
        throw new Error('a row was expected')
    }
    return rowStatus(row)
}

function counted(label: string, percent: null | number): RowStatus {
    return { label, percent, indeterminate: false }
}

describe('rowStatus', () => {
    it.each<[Section, ReleaseStage, number, number, RowStatus]>([
        ['ready', 'queued', 0, 0, counted('queued', null)],
        ['ready', 'hashing', 1, 2, counted('hashing', 50)],
        ['ready', 'checking', 1, 3, counted('checking', 33)],
        ['ready', 'scanning', 2, 2, counted('scanning for malware', 100)],
        ['ready', 'scanning', 0, 0, counted('scanning for malware', null)],
        [
            'ready',
            'looking_up',
            0,
            0,
            { label: 'looking up', percent: null, indeterminate: true },
        ],
        ['ready', 'preparing', 0, 0, counted('preparing', null)],
        ['ready', 'planned', 0, 0, counted('ready', null)],
        ['planning', 'planned', 0, 0, counted('preparing', null)],
        ['ready', 'importing', 1, 4, counted('importing', 25)],
        ['ready', 'imported', 0, 0, counted('imported', null)],
        ['ready', 'skipped', 0, 0, counted('skipped', null)],
        ['ready', 'error', 0, 0, counted('error', null)],
    ])('a %s release %s with %d of %d files', (section, stage, done, total, expected) => {
        expect(statusOf(section, stage, done, total)).toEqual(expected)
    })

    it.each<[string, Section, string]>([
        ['a planning release without progress', 'planning', 'queued'],
        ['a failed release without progress', 'failed', 'failed'],
    ])('%s shows its section', (_name, section, label) => {
        const run = runView({ releases: [readyRelease('a', { section })] })
        const [row] = tableRows([folderRow('a')], run, [])
        expect(row && rowStatus(row).label).toBe(label)
    })

    it('a folder outside a run shows its state, whatever the ended run reported', () => {
        const progress: ReleaseProgress = { id: 'a', stage: 'planned', done: 0, total: 0 }
        const [row] = tableRows([folderRow('a', { state: 'pending' })], null, [progress])
        expect(row && rowStatus(row)).toEqual(counted('pending', null))
    })

    it('a folder outside a run shows its state', () => {
        const [row] = tableRows([folderRow('a', { state: 'stale' })], null, [])
        expect(row && rowStatus(row).label).toBe('stale')
    })
})

describe('tableRows', () => {
    it('adds the run releases that no folder row has, after the folders', () => {
        const run = runView({ releases: [readyRelease('b'), readyRelease('z')] })
        const rows = tableRows([folderRow('a'), folderRow('b')], run, [])
        expect(
            rows.map(row => [row.id, row.folderState, row.release?.id ?? null]),
        ).toEqual([
            ['a', 'pending', null],
            ['b', 'pending', 'b'],
            ['z', null, 'z'],
        ])
    })

    it.each<[FolderState, boolean, boolean]>([
        ['rejected', false, true],
        ['skipped', false, true],
        ['accepted', true, false],
        ['stale', true, false],
    ])('a %s folder is importable: %s, not importable: %s', (state, yes, no) => {
        const [row] = tableRows([folderRow('a', { state })], null, [])
        expect(row && [importable(row), notImportable(row)]).toEqual([yes, no])
    })
})
