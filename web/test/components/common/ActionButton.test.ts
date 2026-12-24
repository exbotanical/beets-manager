import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ActionButton from '../../../src/components/common/ActionButton.vue'

function button(enabled: boolean) {
    return mount(ActionButton, {
        props: { test: 'cancel-all', enabled, reason: 'No job waits.' },
        slots: { default: 'Cancel all' },
    })
}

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
})
