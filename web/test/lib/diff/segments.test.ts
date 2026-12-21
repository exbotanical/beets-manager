import { describe, expect, it } from 'vitest'

import { charSegments } from '../../../src/lib/diff/segments'

describe('charSegments', () => {
    it('marks the characters that a change removes and adds', () => {
        expect(charSegments('Part 1', 'Part I')).toEqual([
            { text: 'Part ', kind: 'same' },
            { text: '1', kind: 'removed' },
            { text: 'I', kind: 'added' },
        ])
    })
})
