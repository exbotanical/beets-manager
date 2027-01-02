import { describe, expect, it } from 'vitest'

import { resolveScheme } from '../../../src/lib/theme/appearance'

import type { AppearanceMode } from '../../../src/api/generated/types.gen'
import type { ColorScheme } from '../../../src/lib/theme/appearance'

describe('resolveScheme', () => {
    it.each<[AppearanceMode, boolean, ColorScheme]>([
        ['system', true, 'dark'],
        ['system', false, 'light'],
        ['light', true, 'light'],
        ['dark', false, 'dark'],
    ])('%s with a dark preference %s gives %s', (mode, dark, scheme) => {
        expect(resolveScheme(mode, dark)).toBe(scheme)
    })
})
