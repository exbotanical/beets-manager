import { describe, expect, it } from 'vitest'

import { ranged, toggled } from '../../../src/components/table/selection'

const ORDER = ['a', 'b', 'c', 'd', 'e']

describe('selection', () => {
    it.each([
        [[], 'b', ['b']],
        [['a', 'b'], 'b', ['a']],
    ])('toggling %j at %s gives %j', (selected, id, expected) => {
        expect(toggled(selected, id)).toEqual(expected)
    })

    it.each([
        ['b', 'e', ['b', 'd', 'e']],
        ['e', 'b', ['b', 'd', 'e']],
        ['c', 'c', []],
    ])('a range from %s to %s selects %j, skipping c', (anchor, target, expected) => {
        const chosen = ranged(ORDER, anchor, target, [], id => id !== 'c')
        expect([...chosen].sort()).toEqual(expected)
    })

    it('keeps the earlier selection', () => {
        expect(ranged(ORDER, 'd', 'e', ['a', 'd'], () => true)).toEqual(['a', 'd', 'e'])
    })
})
