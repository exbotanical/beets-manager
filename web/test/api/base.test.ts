import { afterEach, describe, expect, it } from 'vitest'

import { basePath } from '../../src/api/base'
import { setBase } from '../support/base'

describe('basePath', () => {
    afterEach(() => {
        setBase(null)
    })

    it.each([
        [null, '/'],
        ['/', '/'],
        ['/apps/beets-manager/', '/apps/beets-manager/'],
        ['/apps/beets-manager/review', '/apps/beets-manager/'],
        ['./', '/'],
    ])('is the folder of the base element %s: %s', (href, path) => {
        setBase(href)
        expect(basePath()).toBe(path)
    })
})
