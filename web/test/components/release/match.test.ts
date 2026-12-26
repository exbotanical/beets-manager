import { describe, expect, it } from 'vitest'

import { matchActions, matchFact } from '../../../src/components/release/match'
import { component } from '../../support/views'

import type { ComponentView, MatchState } from '../../../src/api/generated/types.gen'

const BELOW: ComponentView = component('match', 'none', {
    outcome: 'fail',
    failure: { kind: 'below_threshold', similarity: 0.5, threshold: 0.75 },
})

describe('matchFact', () => {
    it.each<[MatchState | null, ComponentView[], ReturnType<typeof matchFact>]>([
        [null, [], null],
        [
            'matched',
            [component('match', 'none')],
            { label: 'Match', note: null, usable: false },
        ],
        [
            'chosen',
            [component('match', 'none')],
            { label: 'Match', note: 'chosen by ID', usable: false },
        ],
        [
            'below_threshold',
            [BELOW],
            { label: 'Best candidate', note: 'below the 75% threshold', usable: true },
        ],
        ['below_threshold', [], { label: 'Best candidate', note: null, usable: true }],
    ])('a match %s with components %j shows as %j', (state, components, expected) => {
        expect(matchFact({ match_state: state, components })).toEqual(expected)
    })
})

describe('matchActions', () => {
    it.each<[ComponentView['outcome'] | null, ReturnType<typeof matchActions>]>([
        ['pass', { matchable: true, open: false }],
        ['fail', { matchable: true, open: true }],
        ['blocked', { matchable: false, open: false }],
        ['not_run', { matchable: false, open: false }],
        [null, { matchable: false, open: false }],
    ])('a match whose outcome is %s offers %j', (outcome, expected) => {
        const components =
            outcome === null
                ? [component('malware', 'none')]
                : [component('match', 'none', { outcome })]
        expect(matchActions({ components })).toEqual(expected)
    })
})
