import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import BulkActions from '../../../src/components/run/BulkActions.vue'

describe('BulkActions', () => {
    it.each([
        ['bulk-select-matching', 'selectMatching'],
        ['bulk-clear', 'clear'],
    ])('asks the page to %s', async (button, event) => {
        const wrapper = mount(BulkActions, { props: { count: 3 } })
        await wrapper.get(`[data-test=${button}]`).trigger('click')
        expect([
            wrapper.get('.bulk-count').text(),
            Object.keys(wrapper.emitted()),
        ]).toEqual(['3 selected', expect.arrayContaining([event])])
    })
})
