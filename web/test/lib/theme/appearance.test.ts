import { describe, expect, it } from 'vitest'

import {
    APPEARANCE_KEY,
    resolveScheme,
    storedScheme,
} from '../../../src/lib/theme/appearance'

import type { Appearance } from '../../../src/api/generated/types.gen'
import type { ColorScheme } from '../../../src/lib/theme/appearance'

function storage(value: null | string): Pick<Storage, 'getItem'> {
    return { getItem: key => (key === APPEARANCE_KEY ? value : null) }
}

describe('resolveScheme', () => {
    it.each<[Appearance, ColorScheme | null, boolean, ColorScheme]>([
        ['system_default', null, true, 'dark'],
        ['system_default', null, false, 'light'],
        ['light', null, true, 'light'],
        ['dark', null, false, 'dark'],
        ['light', 'dark', false, 'dark'],
        ['system_default', 'light', true, 'light'],
    ])(
        '%s with %s stored and a dark preference %s gives %s',
        (appearance, stored, dark, scheme) => {
            expect(resolveScheme(appearance, stored, dark)).toBe(scheme)
        },
    )
})

describe('storedScheme', () => {
    it.each<[null | string, ColorScheme | null]>([
        [null, null],
        ['sepia', null],
        ['dark', 'dark'],
    ])('reads %s as %s', (value, scheme) => {
        expect(storedScheme(storage(value))).toBe(scheme)
    })
})
