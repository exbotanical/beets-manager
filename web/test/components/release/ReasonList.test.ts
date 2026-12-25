import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import ReasonList from '../../../src/components/release/ReasonList.vue'
import { tooltips, widths } from '../../support/tooltips'
import { damaged, stopped } from '../../support/views'

import type { ReasonView } from '../../../src/api/generated/types.gen'

function list(reason: ReasonView, compact = false) {
    return mount(ReasonList, { props: { reason, compact } })
}

afterEach(() => {
    document.body.innerHTML = ''
})

describe('ReasonList', () => {
    it('shows each stopping check with its icon, its label, and its facts', () => {
        const wrapper = list(stopped('decode', 'Audio decoding', damaged('01.flac', 51)))
        const line = wrapper.get('.reason-line')
        expect([
            line.attributes('data-outcome'),
            line.find('.reason-icon').exists(),
            line.get('.reason-label').text(),
            line.get('code').text(),
            line.text(),
        ]).toEqual([
            'fail',
            true,
            'Audio decoding:',
            '01.flac',
            'Audio decoding: 51 damaged frames in 01.flac',
        ])
    })

    it('leaves out the icons of a compact list', () => {
        const wrapper = list({ kind: 'gone' }, true)
        expect([wrapper.find('.reason-icon').exists(), wrapper.text()]).toEqual([
            false,
            'The folder no longer exists',
        ])
    })

    it('shows the first two lines of a compact list, and counts the others in a tooltip', async () => {
        const reason: ReasonView = {
            kind: 'not_accepted',
            stoppers: ['content', 'decode', 'flac', 'match'].map(name => ({
                name,
                label: name,
                outcome: 'blocked',
                failure: null,
                blocked_by: null,
            })),
        }
        const wrapper = mount(ReasonList, {
            props: { reason, compact: true },
            attachTo: document.body,
        })
        const shown = wrapper.findAll('.reason-line').length
        const more = wrapper.get('[data-test=reason-more]')
        await more.trigger('focus')
        await flushPromises()
        expect([shown, more.text(), tooltips()]).toEqual([
            2,
            '+2 more',
            [
                'content: Did not run; decode: Did not run; flac: Did not run; match: Did not run',
            ],
        ])
        wrapper.unmount()
    })

    it.each([
        ['a cut line', 300, 120, ['Audio decoding: 51 damaged frames in 01.flac'], '0'],
        ['a line that fits', 120, 120, [], undefined],
    ])(
        'shows %s of a compact list in a tooltip on focus',
        async (_name, scroll, client, shown, tabindex) => {
            const reason = stopped('decode', 'Audio decoding', damaged('01.flac', 51))
            const wrapper = mount(ReasonList, {
                props: { reason, compact: true },
                attachTo: document.body,
            })
            widths(wrapper.get('.truncate').element, scroll, client)
            await wrapper.get('.reason-text').trigger('focus')
            await flushPromises()
            expect([
                tooltips(),
                wrapper.get('.reason-text').attributes('tabindex'),
            ]).toEqual([shown, tabindex])
            wrapper.unmount()
        },
    )
})
