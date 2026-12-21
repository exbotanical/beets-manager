import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import CheckList from '../../../src/components/release/CheckList.vue'
import { component } from '../../support/views'

const COMPONENTS = [
    component('malware', 'none'),
    component('decode', 'justify', {
        outcome: 'fail',
        detail: '01.flac: 51 damaged frames',
        findings: [{ severity: 'failure', path: '01.flac', detail: '51 damaged frames' }],
        suggestion: 'decode: 51 damaged frames on 1 of 2 files',
    }),
    component('type', 'none'),
]

function list(editable: boolean) {
    return mount(CheckList, { props: { components: COMPONENTS, editable } })
}

function checks(wrapper: ReturnType<typeof list>): (string | undefined)[] {
    return wrapper.findAll('li.check').map(item => item.attributes('data-check'))
}

describe('CheckList', () => {
    it('shows the failing check and folds the passes into one row', async () => {
        const wrapper = list(false)
        const folded = checks(wrapper)
        await wrapper.get('[data-test=passed-checks]').trigger('click')
        expect([folded, checks(wrapper)]).toEqual([
            ['decode'],
            ['decode', 'malware', 'type'],
        ])
    })

    it('names each check by its label, with its identifier beside it', async () => {
        const wrapper = list(false)
        await wrapper.get('[data-test=passed-checks]').trigger('click')
        expect(
            wrapper
                .findAll('li.check')
                .map(item => [
                    item.get('.check-label').text(),
                    item.get('.check-id').text(),
                ]),
        ).toEqual([
            ['Label of decode', 'decode'],
            ['Label of malware', 'malware'],
            ['Label of type', 'type'],
        ])
    })

    it('shows a check row findings once it is expanded', async () => {
        const wrapper = list(false)
        const hidden = wrapper.find('.finding').exists()
        await wrapper.get('[data-test=findings-decode]').trigger('click')
        expect([hidden, wrapper.get('.finding').text()]).toEqual([
            false,
            expect.stringContaining('51 damaged frames'),
        ])
    })

    it.each([
        [true, 1],
        [false, 0],
    ])('editable %s renders %i override switch on the failing row', (editable, count) => {
        const row = list(editable).get('[data-check=decode]')
        expect(row.findAll('[role=switch]')).toHaveLength(count)
    })

    it('names the check of an override', async () => {
        const wrapper = list(true)
        await wrapper.get('[data-check=decode] [role=switch]').trigger('click')
        expect(wrapper.emitted('override')).toEqual([
            ['decode', true, 'decode: 51 damaged frames on 1 of 2 files'],
        ])
    })
})
