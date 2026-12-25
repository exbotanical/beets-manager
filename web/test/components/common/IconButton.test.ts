import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import IconButton from '../../../src/components/common/IconButton.vue'
import { tooltips } from '../../support/tooltips'

function button(enabled: boolean) {
    return mount(IconButton, {
        props: {
            test: 'clear',
            icon: 'close',
            label: 'Clear finished',
            enabled,
            reason: 'No job has ended.',
            keys: ['C'],
        },
        attachTo: document.body,
    })
}

afterEach(() => {
    document.body.innerHTML = ''
})

describe('IconButton', () => {
    it('names itself, shows no text, and shows its label and keys in a tooltip on focus', async () => {
        const wrapper = button(true)
        await wrapper.get('button').trigger('focus')
        await flushPromises()
        expect([
            wrapper.get('button').attributes('aria-label'),
            wrapper.get('button').text(),
            tooltips(),
        ]).toEqual(['Clear finished', '', ['Clear finishedC']])
        wrapper.unmount()
    })

    it('acts on a click while enabled', async () => {
        const wrapper = button(true)
        await wrapper.get('button').trigger('click')
        expect(wrapper.emitted('act')).toEqual([[]])
        wrapper.unmount()
    })

    it('stays rendered while disabled, and says why', () => {
        const wrapper = button(false)
        const element = wrapper.get('button')
        expect([
            element.attributes('disabled'),
            element.attributes('title'),
            wrapper.get('[data-test=clear-reason]').text(),
        ]).toEqual(['', 'No job has ended.', 'No job has ended.'])
        wrapper.unmount()
    })
})
