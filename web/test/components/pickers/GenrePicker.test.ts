import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import GenrePicker from '../../../src/components/pickers/GenrePicker.vue'

import type { GenreOption } from '../../../src/api/generated/types.gen'

const OPTIONS: GenreOption[] = [
    { name: 'Minimalism', category: null },
    { name: 'Classical', category: 'Western Art Music' },
]

function picker(modelValue: string[]) {
    return mount(GenrePicker, {
        props: { modelValue, options: OPTIONS, proposals: [] },
        attachTo: document.body,
    })
}

describe('GenrePicker', () => {
    it('reports a typed genre that no option has', async () => {
        const wrapper = picker([])
        const input = wrapper.get('input')
        await input.setValue('Zeuhl')
        await input.trigger('keydown', { key: 'Enter' })
        expect(wrapper.emitted('add')).toEqual([['Zeuhl']])
        wrapper.unmount()
    })

    it('offers the category that a chosen genre names', async () => {
        const wrapper = picker(['Classical'])
        await wrapper.get('[data-test=set-category]').trigger('click')
        expect(wrapper.emitted('setCategory')).toEqual([['Western Art Music']])
        wrapper.unmount()
    })

    it('chooses the option that the arrow keys highlight, with no style element', async () => {
        const wrapper = picker([])
        const input = wrapper.get('input')
        for (const key of ['ArrowDown', 'ArrowDown']) {
            await input.trigger('keydown', { key })
            await flushPromises()
        }
        const highlighted = document.querySelector(
            '.option[data-highlighted]',
        )?.textContent
        const styles = document.querySelectorAll('style').length
        await input.trigger('keydown', { key: 'Enter' })
        await flushPromises()
        expect([
            highlighted?.trim(),
            styles,
            wrapper.emitted('update:modelValue')?.[0],
        ]).toEqual(['Classical (Western Art Music)', 0, [['Classical']]])
        wrapper.unmount()
    })
})
