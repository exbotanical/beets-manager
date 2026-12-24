import { afterEach, describe, expect, it } from 'vitest'

import { coverUrl } from '../../src/api/covers'
import { setBase } from '../support/base'

describe('coverUrl', () => {
    afterEach(() => {
        setBase(null)
    })

    it.each([
        [null, '/api/releases/a%2Fb/cover'],
        ['/apps/beets-manager/', '/apps/beets-manager/api/releases/a%2Fb/cover'],
    ])('is below the base element %s: %s', (href, url) => {
        setBase(href)
        expect(coverUrl('a/b')).toBe(url)
    })
})
