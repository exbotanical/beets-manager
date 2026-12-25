import { describe, expect, it } from 'vitest'

import { nextOrder, sortedRows, stateRank } from '../../../src/components/table/order'
import { jobSummary, readyRelease } from '../../support/views'

import type { JobState } from '../../../src/api/events'
import type { SortOrder } from '../../../src/components/table/order'
import type { TableRow } from '../../../src/components/table/rows'

function row(name: string, fields: Partial<TableRow> = {}): TableRow {
    return {
        id: name,
        name,
        notUtf8: false,
        rawName: null,
        folderState: 'pending',
        reason: null,
        job: null,
        progress: null,
        queueKnown: true,
        ...fields,
    }
}

function withJob(name: string, state: JobState): TableRow {
    return row(name, { job: jobSummary(readyRelease(name), { state }) })
}

const NAMES = [row('b 10'), row('B 9'), row('a'), row('Ä')]

describe('sortedRows', () => {
    it.each([
        [null, ['b 10', 'B 9', 'a', 'Ä']],
        [{ column: 'name', direction: 'ascending' }, ['a', 'Ä', 'B 9', 'b 10']],
        [{ column: 'name', direction: 'descending' }, ['b 10', 'B 9', 'a', 'Ä']],
    ] as [null | SortOrder, string[]][])(
        'orders the rows by %j, ignoring case and accents, reading numbers as numbers, keeping ties',
        (order, expected) => {
            expect(sortedRows(NAMES, order).map(sorted => sorted.name)).toEqual(expected)
        },
    )

    it('orders by state rank, and by name within a state', () => {
        const rows = [
            row('pending folder'),
            withJob('queued', 'queued'),
            withJob('b ready', 'ready'),
            withJob('a ready', 'ready'),
            withJob('importing', 'importing'),
            row('accepted folder', { folderState: 'accepted' }),
        ]
        expect(
            sortedRows(rows, { column: 'state', direction: 'ascending' }).map(
                sorted => sorted.name,
            ),
        ).toEqual([
            'a ready',
            'b ready',
            'importing',
            'queued',
            'accepted folder',
            'pending folder',
        ])
    })
})

describe('stateRank', () => {
    it('ranks every job before every folder without a job', () => {
        expect(stateRank(withJob('x', 'cancelled'))).toBeLessThan(
            stateRank(row('y', { folderState: 'accepted' })),
        )
    })
})

describe('nextOrder', () => {
    it.each([
        [null, 'name', { column: 'name', direction: 'ascending' }],
        [
            { column: 'name', direction: 'ascending' },
            'name',
            { column: 'name', direction: 'descending' },
        ],
        [{ column: 'name', direction: 'descending' }, 'name', null],
        [
            { column: 'name', direction: 'descending' },
            'state',
            { column: 'state', direction: 'ascending' },
        ],
    ] as [null | SortOrder, SortOrder['column'], null | SortOrder][])(
        'turns %j into the next order on a click on %s',
        (order, column, expected) => {
            expect(nextOrder(order, column)).toEqual(expected)
        },
    )
})
