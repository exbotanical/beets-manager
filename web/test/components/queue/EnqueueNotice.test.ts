import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import EnqueueNotice from '../../../src/components/queue/EnqueueNotice.vue'

import type { EnqueueResult } from '../../../src/api/generated/types.gen'

const SKIPPED = [
    { id: 'a', name: 'Steve Reich - Drumming' },
    { id: 'b', name: 'Terry Riley - In C' },
]

describe('EnqueueNotice', () => {
    it.each<[string, EnqueueResult, string]>([
        ['one folder', { jobs: ['j1'], skipped: [] }, 'Queued 1 folder.'],
        [
            'no folder',
            { jobs: [], skipped: SKIPPED.slice(0, 1) },
            'Queued no folder; 1 was already queued',
        ],
        [
            'folders, and skips some',
            { jobs: ['j1', 'j2', 'j3'], skipped: SKIPPED },
            'Queued 3 folders; 2 were already queued',
        ],
    ])('counts what it queued when it queued %s', (_name, result, text) => {
        const wrapper = mount(EnqueueNotice, { props: { result } })
        expect(wrapper.get('[data-test=enqueue-notice]').text()).toBe(text)
    })

    it('lists the skipped folders behind a disclosure', async () => {
        const wrapper = mount(EnqueueNotice, {
            props: { result: { jobs: ['j1'], skipped: SKIPPED } },
            attachTo: document.body,
        })
        const hidden = wrapper.findAll('.names-list li').length
        await wrapper.get('[data-test=skipped-names]').trigger('click')
        expect([
            hidden,
            wrapper.findAll('.names-list li').map(item => item.text()),
        ]).toEqual([0, ['Steve Reich - Drumming', 'Terry Riley - In C']])
        wrapper.unmount()
    })
})
