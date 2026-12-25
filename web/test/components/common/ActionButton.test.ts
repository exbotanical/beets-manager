import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import ActionButton from '../../../src/components/common/ActionButton.vue'
import { tooltips } from '../../support/tooltips'

function button(enabled: boolean) {
    return mount(ActionButton, {
        props: { test: 'cancel-all', enabled, reason: 'No job waits.' },
        slots: { default: 'Cancel all' },
    })
}

afterEach(() => {
    document.body.innerHTML = ''
})

describe('ActionButton', () => {
    it('stays rendered while disabled and names its reason as its description', () => {
        const wrapper = button(false)
        const rendered = wrapper.get('[data-test=cancel-all]')
        const reason = wrapper.get('[data-test=cancel-all-reason]')
        expect([
            rendered.text(),
            rendered.attributes('disabled'),
            rendered.attributes('aria-describedby') === reason.attributes('id'),
            reason.text(),
        ]).toEqual(['Cancel all', '', true, 'No job waits.'])
    })

    it('acts while enabled and states no reason', async () => {
        const wrapper = button(true)
        await wrapper.get('[data-test=cancel-all]').trigger('click')
        expect([
            wrapper.emitted('act'),
            wrapper.find('[data-test=cancel-all-reason]').exists(),
        ]).toEqual([[[]], false])
    })

    it('shows the keys of its shortcut in a tooltip on focus, outside its text', async () => {
        const wrapper = mount(ActionButton, {
            props: { test: 'import-selected', enabled: true, reason: '', keys: ['I'] },
            slots: { default: 'Queue selected' },
            attachTo: document.body,
        })
        await wrapper.get('button').trigger('focus')
        await flushPromises()
        expect([wrapper.get('button').text(), tooltips()]).toEqual([
            'Queue selected',
            ['ShortcutI'],
        ])
        wrapper.unmount()
    })
})
