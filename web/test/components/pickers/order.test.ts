import { describe, expect, it } from 'vitest'

import { moved } from '../../../src/components/pickers/order'

describe('moved', () => {
    it.each<[number, number, string[]]>([
        [2, 0, ['c', 'a', 'b']],
        [0, 2, ['b', 'c', 'a']],
        [1, 1, ['a', 'b', 'c']],
        [0, -1, ['a', 'b', 'c']],
        [2, 3, ['a', 'b', 'c']],
    ])('moves the item at %d to %d', (from, to, expected) => {
        expect(moved(['a', 'b', 'c'], from, to)).toEqual(expected)
    })
})
