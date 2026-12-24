import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import BulkActions from '../../../src/components/queue/BulkActions.vue'

describe('BulkActions', () => {
    it.each([
        ['bulk-select-matching', 'selectMatching'],
        ['bulk-clear', 'clear'],
        ['bulk-edit', 'edit'],
    ])('asks the page to %s', async (button, event) => {
        const wrapper = mount(BulkActions, {
            props: { count: 3, editable: 2, editing: false },
        })
        await wrapper.get(`[data-test=${button}]`).trigger('click')
        expect([
            wrapper.get('.bulk-count').text(),
            Object.keys(wrapper.emitted()),
        ]).toEqual(['3 selected', expect.arrayContaining([event])])
    })

    it.each([
        [1, false, 'Select two or more releases'],
        [2, true, 'The bulk editor is open.'],
    ])(
        'disables Edit with %d editable releases while editing is %s, and says why',
        (editable, editing, reason) => {
            const wrapper = mount(BulkActions, { props: { count: 3, editable, editing } })
            expect([
                wrapper.get('[data-test=bulk-edit]').attributes('disabled'),
                wrapper.get('[data-test=bulk-edit-reason]').text(),
            ]).toEqual(['', expect.stringContaining(reason)])
        },
    )
})
