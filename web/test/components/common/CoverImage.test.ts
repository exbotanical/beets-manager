import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import CoverImage from '../../../src/components/common/CoverImage.vue'

const ID = 'a'.repeat(64)

function cover() {
    return mount(CoverImage, { props: { release: ID, size: 'row' } })
}

describe('CoverImage', () => {
    it('loads the cover of its release by ID', () => {
        expect(cover().get('img').attributes('src')).toBe(`/api/releases/${ID}/cover`)
    })

    it('is loading until the image loads', async () => {
        const wrapper = cover()
        const before = wrapper.get('.cover').attributes('data-state')
        await wrapper.get('img').trigger('load')
        expect([before, wrapper.get('.cover').attributes('data-state')]).toEqual([
            'loading',
            'loaded',
        ])
    })

    it('shows the empty cover when the release has none', async () => {
        const wrapper = cover()
        await wrapper.get('img').trigger('error')
        const span = wrapper.get('.cover')
        expect([
            span.attributes('data-state'),
            span.classes('cover-empty'),
            wrapper.find('img').exists(),
        ]).toEqual(['missing', true, false])
    })

    it('loads again for another release', async () => {
        const wrapper = cover()
        await wrapper.get('img').trigger('error')
        await wrapper.setProps({ release: 'b'.repeat(64) })
        expect([
            wrapper.get('.cover').attributes('data-state'),
            wrapper.find('img').exists(),
        ]).toEqual(['loading', true])
    })
})
