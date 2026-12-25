import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import CategoryPicker from '../../../src/components/pickers/CategoryPicker.vue'

import type { ProposalView } from '../../../src/api/generated/types.gen'

const OPTIONS = ['Jazz', 'Rock', 'Western Art Music']

function picker(proposal: null | ProposalView = null) {
    return mount(CategoryPicker, {
        props: { modelValue: '', options: OPTIONS, proposal },
        attachTo: document.body,
    })
}

describe('CategoryPicker', () => {
    it.each<[string, ProposalView, null | string]>([
        [
            'a category',
            { value: 'Jazz', source: 'albums by Charles Mingus' },
            'proposed: Jazz (albums by Charles Mingus)',
        ],
        ['no category', { value: '', source: 'albums by Chisanahana' }, null],
    ])('shows the proposal of %s only when it names one', (_name, proposal, text) => {
        const wrapper = picker(proposal)
        const shown = wrapper.find('.field-source')
        expect(shown.exists() ? shown.text() : null).toBe(text)
        wrapper.unmount()
    })

    it('opens its list without a style element', async () => {
        const wrapper = picker()
        await wrapper.get('input').trigger('keydown', { key: 'ArrowDown' })
        await flushPromises()
        expect([
            document.querySelectorAll('.listbox .option').length,
            document.querySelectorAll('style').length,
        ]).toEqual([3, 0])
        wrapper.unmount()
    })

    it('chooses the option that the arrow keys highlight', async () => {
        const wrapper = picker()
        const input = wrapper.get('input')
        await input.trigger('keydown', { key: 'ArrowDown' })
        await flushPromises()
        await input.trigger('keydown', { key: 'ArrowDown' })
        await flushPromises()
        const highlighted = document.querySelector(
            '.option[data-highlighted]',
        )?.textContent
        await input.trigger('keydown', { key: 'Enter' })
        await flushPromises()
        expect([highlighted?.trim(), wrapper.emitted('update:modelValue')?.[0]]).toEqual([
            'Rock',
            ['Rock'],
        ])
        wrapper.unmount()
    })

    it('sends only the highlighted option on Enter, after typed text and on blur', async () => {
        const wrapper = picker()
        const input = wrapper.get('input')
        await input.setValue('r')
        await flushPromises()
        await input.trigger('keydown', { key: 'ArrowDown' })
        await flushPromises()
        const highlighted = document
            .querySelector('.option[data-highlighted]')
            ?.textContent.trim()
        await input.trigger('keydown', { key: 'Enter' })
        await flushPromises()
        await input.trigger('blur')
        await flushPromises()
        expect(wrapper.emitted('update:modelValue')).toEqual([[highlighted]])
        expect(OPTIONS).toContain(highlighted)
        wrapper.unmount()
    })

    it('sends the typed text on Enter when no option is listed', async () => {
        const wrapper = picker()
        const input = wrapper.get('input')
        await input.setValue('Kosmische')
        await flushPromises()
        await input.trigger('keydown', { key: 'Enter' })
        await flushPromises()
        await input.trigger('blur')
        await flushPromises()
        expect(wrapper.emitted('update:modelValue')).toEqual([['Kosmische']])
        wrapper.unmount()
    })
})
