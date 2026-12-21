import { describe, expect, it } from 'vitest'

import {
    batchRequest,
    categorySummary,
    editedState,
    flagState,
    flagTally,
    genreTallies,
    NO_EDITS,
    overrideGroups,
    pendingChanges,
    toggledFlag,
    toggleGenre,
    triState,
} from '../../../src/components/run/bulk'
import { component, preview, readyRelease } from '../../support/views'

import type { ReleaseView } from '../../../src/api/generated/types.gen'
import type { BulkEdits, Tally } from '../../../src/components/run/bulk'

function ready(
    id: string,
    category: string,
    genres: string[],
    replace = false,
): ReleaseView {
    return readyRelease(id, {
        choice: { category, genres, replace, include: true },
        preview: preview({ replacement: replace ? preview().replacement : null }),
    })
}

const DECODE = component('decode', 'justify', {
    label: 'Audio decoding',
    outcome: 'fail',
    suggestion: 'decode: 51 damaged frames',
})
const MALWARE = component('malware', 'none', { label: 'Malware scan', outcome: 'fail' })
const FAILED = readyRelease('f', {
    section: 'failed',
    choice: null,
    components: [DECODE],
})
const INFECTED = readyRelease('m', {
    section: 'failed',
    choice: null,
    components: [MALWARE],
})
// Release a has Folk and Ambient, and replaces an album; b and c have no genre.
const RELEASES = [
    ready('a', 'Folk', ['Folk', 'Ambient'], true),
    ready('b', 'Folk', []),
    ready('c', 'Jazz', []),
]
const FOLK: Tally = { value: 'Folk', count: 1, total: 3, state: 'some' }

describe('triState', () => {
    it.each([
        [0, 3, 'none'],
        [1, 3, 'some'],
        [3, 3, 'all'],
        [0, 0, 'none'],
    ])('reads %i of %i as %s', (count, total, state) => {
        expect(triState(count, total)).toBe(state)
    })
})

describe('the tallies of the selected releases', () => {
    it('counts each genre over the releases that have a choice', () => {
        expect(genreTallies([...RELEASES, FAILED])).toEqual([
            FOLK,
            { value: 'Ambient', count: 1, total: 3, state: 'some' },
        ])
    })

    it.each([
        [RELEASES, { shared: null, distinct: 2 }],
        [RELEASES.slice(0, 2), { shared: 'Folk', distinct: 1 }],
    ])('summarises the categories', (releases, summary) => {
        expect(categorySummary(releases)).toEqual(summary)
    })

    it('counts Replace over the releases that replace an album, and Import over all', () => {
        expect([flagTally(RELEASES, 'replace'), flagTally(RELEASES, 'include')]).toEqual([
            { value: 'replace', count: 1, total: 1, state: 'all' },
            { value: 'include', count: 3, total: 3, state: 'all' },
        ])
    })

    it('groups the failures by check, with those that no override accepts', () => {
        const groups = overrideGroups([...RELEASES, FAILED, INFECTED])
        expect(
            groups.map(group => [
                group.check,
                group.releases.map(r => r.id),
                group.total,
                group.suggestion,
            ]),
        ).toEqual([
            ['decode', ['f'], 5, 'decode: 51 damaged frames'],
            ['malware', ['m'], 5, ''],
        ])
    })
})

describe('the toggles', () => {
    const CHECKED: Tally = { ...FOLK, count: 3, state: 'all' }

    it.each([
        ['adds a mixed genre', FOLK, NO_EDITS, { added: ['Folk'], removed: [] }, 'all'],
        [
            'removes a checked genre',
            CHECKED,
            NO_EDITS,
            { added: [], removed: ['Folk'] },
            'none',
        ],
        [
            'adds an unchecked genre',
            { ...FOLK, count: 0, state: 'none' as const },
            NO_EDITS,
            { added: ['Folk'], removed: [] },
            'all',
        ],
        [
            'undoes an addition',
            FOLK,
            { ...NO_EDITS, added: ['Folk'] },
            { added: [], removed: [] },
            'some',
        ],
        [
            'undoes a removal',
            CHECKED,
            { ...NO_EDITS, removed: ['Folk'] },
            { added: [], removed: [] },
            'all',
        ],
    ] satisfies [
        string,
        Tally,
        BulkEdits,
        Pick<BulkEdits, 'added' | 'removed'>,
        string,
    ][])('%s', (_name, item, edits, expected, state) => {
        const next = toggleGenre(edits, item)
        expect([
            { added: next.added, removed: next.removed },
            editedState(item, next),
        ]).toEqual([expected, state])
    })

    it.each([
        [null, 'some', true, 'all'],
        [null, 'none', true, 'all'],
        [null, 'all', false, 'none'],
        [true, 'some', null, 'some'],
    ] as const)('turns a flag edited %s at %s into %s', (edit, state, next, shown) => {
        const item: Tally = { value: 'include', count: 1, total: 3, state }
        const toggled = toggledFlag(edit, item)
        expect([toggled, flagState(toggled, item)]).toEqual([next, shown])
    })
})

describe('the pending changes', () => {
    const EDITS: BulkEdits = {
        category: 'British Folk',
        added: ['Folk', 'Drone'],
        removed: ['Ambient'],
        replace: true,
        include: false,
        overrides: { decode: 'bought from the label' },
    }
    const SELECTED = [...RELEASES, FAILED, INFECTED]

    it('lists each edit with the releases it changes', () => {
        expect(pendingChanges(EDITS, SELECTED)).toEqual([
            'Category → British Folk on 3 releases',
            'Add Folk to 2 releases',
            'Add Drone to 3 releases',
            'Remove Ambient from 1 release',
            'Replace the library album of 1 release',
            'Skip 3 releases in the import',
            'Override Audio decoding on 1 release',
        ])
    })

    it('sends the edits as one batch: the choice of the ready releases, each override on its own', () => {
        expect(batchRequest(EDITS, SELECTED)).toEqual({
            releases: ['a', 'b', 'c'],
            overrides: [
                {
                    check: 'decode',
                    enabled: true,
                    justification: 'bought from the label',
                    releases: ['f'],
                },
            ],
            category: 'British Folk',
            add_genres: ['Folk', 'Drone'],
            remove_genres: ['Ambient'],
            replace: true,
            include: false,
        })
    })

    it.each([
        ['no edit', NO_EDITS, null],
        [
            'an override alone',
            { ...NO_EDITS, overrides: { decode: 'x' } },
            expect.objectContaining({
                releases: [],
                overrides: [expect.objectContaining({ releases: ['f'] })],
            }),
        ],
    ])('sends %s', (_name, edits, body) => {
        expect(batchRequest(edits, SELECTED)).toEqual(body)
    })
})
