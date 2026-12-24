import { describe, expect, it } from 'vitest'

import { byteSize } from '../../../src/components/queue/size'

// Each case is what rich.filesize.decimal, which the CLI prints sizes with, returns.
describe('byteSize', () => {
    it.each([
        [0, '0 bytes'],
        [1, '1 byte'],
        [999, '999 bytes'],
        [1000, '1.0 kB'],
        [1024, '1.0 kB'],
        [1050, '1.1 kB'],
        [1150, '1.1 kB'],
        [1250, '1.2 kB'],
        [1350, '1.4 kB'],
        [1750, '1.8 kB'],
        [2250, '2.2 kB'],
        [3277, '3.3 kB'],
        [10_240, '10.2 kB'],
        [999_950, '1,000.0 kB'],
        [999_999, '1,000.0 kB'],
        [5_242_880, '5.2 MB'],
        [1_234_567_890, '1.2 GB'],
        [987_654_321_098, '987.7 GB'],
        [3 * 1000 ** 5, '3.0 PB'],
        [1000 ** 9, '1,000.0 YB'],
    ])('writes %i bytes as %s', (bytes, text) => {
        expect(byteSize(bytes)).toBe(text)
    })
})
