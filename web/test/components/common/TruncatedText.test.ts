import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import TruncatedText from '../../../src/components/common/TruncatedText.vue'
import { heights, tooltips, widths } from '../../support/tooltips'

const TEXT = 'Steve Reich/Music for 18 Musicians'

afterEach(() => {
    document.body.innerHTML = ''
})

describe('TruncatedText', () => {
    it.each([
        ['a cut text', 300, 120, [TEXT]],
        ['a text that fits', 120, 120, []],
    ])('shows %s in a tooltip on focus: %j', async (_name, scroll, client, shown) => {
        const wrapper = mount(TruncatedText, {
            props: { text: TEXT },
            attachTo: document.body,
        })
        widths(wrapper.get('.truncate').element, scroll, client)
        await wrapper.get('.truncated').trigger('focus')
        await flushPromises()
        expect(tooltips()).toEqual(shown)
        wrapper.unmount()
    })

    it.each([
        ['a text cut after its second line', 60, 36, [TEXT]],
        ['a text of two lines', 36, 36, []],
    ])('shows %s in a tooltip on focus', async (_name, scroll, client, shown) => {
        const wrapper = mount(TruncatedText, {
            props: { text: TEXT, lines: 2 },
            attachTo: document.body,
        })
        heights(wrapper.get('.clamp').element, scroll, client)
        await wrapper.get('.truncated').trigger('focus')
        await flushPromises()
        expect(tooltips()).toEqual(shown)
        wrapper.unmount()
    })

    it('measures a new text again, so that only a cut text is a tab stop', async () => {
        const wrapper = mount(TruncatedText, { props: { text: 'Steve Reich' } })
        const box = wrapper.get('.truncate').element
        const fitting = wrapper.get('.truncated').attributes('tabindex')
        widths(box, 300, 120)
        await wrapper.setProps({ text: TEXT })
        const cut = wrapper.get('.truncated').attributes('tabindex')
        widths(box, 80, 120)
        await wrapper.setProps({ text: 'Steve Reich' })
        expect([fitting, cut, wrapper.get('.truncated').attributes('tabindex')]).toEqual([
            undefined,
            '0',
            undefined,
        ])
    })

    it('keeps the full text in the page for assistive technology', () => {
        const wrapper = mount(TruncatedText, { props: { text: TEXT } })
        expect(wrapper.get('.truncate').text()).toBe(TEXT)
    })

    it('passes a click to a button trigger', async () => {
        const clicks: string[] = []
        const wrapper = mount(TruncatedText, {
            props: { text: TEXT, as: 'button' },
            attrs: { onClick: () => clicks.push('click') },
        })
        await wrapper.get('button').trigger('click')
        expect(clicks).toEqual(['click'])
    })
})
