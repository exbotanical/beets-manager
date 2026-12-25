import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ReasonList from '../../../src/components/release/ReasonList.vue'
import { damaged, stopped } from '../../support/views'

import type { ReasonView } from '../../../src/api/generated/types.gen'

function list(reason: ReasonView, compact = false) {
    return mount(ReasonList, { props: { reason, compact } })
}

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
})
