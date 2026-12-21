import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { client } from '../../../src/api/generated/client.gen'
import CategoryPicker from '../../../src/components/pickers/CategoryPicker.vue'
import BulkEditor from '../../../src/components/run/BulkEditor.vue'
import { readyRelease, runView } from '../../support/views'

import type { RunView } from '../../../src/api/generated/types.gen'

const JSON_HEADERS = { 'content-type': 'application/json' }

/** Accepts every POST; returns each POST's path and body. */
function posting(): [string, unknown][] {
    const posted: [string, unknown][] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
            const request = input instanceof Request ? input : new Request(input, init)
            const body: unknown = await request.json()
            posted.push([new URL(request.url).pathname, body])
            return new Response('null', { status: 202, headers: JSON_HEADERS })
        },
    })
    return posted
}

const RUN = runView({
    releases: [
        readyRelease('a', {
            choice: {
                category: 'Folk',
                genres: ['Folk', 'Ambient'],
                replace: false,
                include: true,
            },
        }),
        readyRelease('b', {
            choice: { category: 'Jazz', genres: [], replace: false, include: true },
        }),
    ],
})

function editor(run: RunView) {
    return mount(BulkEditor, {
        props: { releases: run.releases, run },
        attachTo: document.body,
    })
}

describe('BulkEditor', () => {
    it('shows a mixed category and the count of each genre with its state', () => {
        const wrapper = editor(RUN)
        expect([
            wrapper.get('h2').text(),
            wrapper.get('[data-test=bulk-category] input').attributes('placeholder'),
            wrapper
                .findAll('.tristate-list [role=checkbox]')
                .map(box => [box.text(), box.attributes('aria-checked')]),
        ]).toEqual([
            'Editing 2 releases',
            'Mixed (2 categories)',
            [
                ['Folk · 1 of 2', 'mixed'],
                ['Ambient · 1 of 2', 'mixed'],
            ],
        ])
        wrapper.unmount()
    })

    it('lists the pending edits and applies them in one batch', async () => {
        const posted = posting()
        const wrapper = editor(RUN)
        wrapper.findComponent(CategoryPicker).vm.$emit('update:modelValue', 'Drone')
        await wrapper.get('[data-test="genre-Folk"]').trigger('click')
        const pending = wrapper
            .findAll('[data-test=bulk-pending] li')
            .map(item => item.text())
        await wrapper.get('[data-test=bulk-apply]').trigger('click')
        await flushPromises()
        expect([
            pending,
            posted,
            wrapper.find('[data-test=bulk-pending]').exists(),
        ]).toEqual([
            ['Category → Drone on 2 releases', 'Add Folk to 1 release'],
            [
                [
                    '/api/run/batch',
                    {
                        releases: ['a', 'b'],
                        overrides: [],
                        category: 'Drone',
                        add_genres: ['Folk'],
                        remove_genres: [],
                        replace: null,
                        include: null,
                    },
                ],
            ],
            false,
        ])
        wrapper.unmount()
    })

    it('undoes the last batch', async () => {
        const posted = posting()
        const wrapper = editor({ ...RUN, undo: 'set category Jazz on 2 releases' })
        await wrapper.get('[data-test=undo]').trigger('click')
        await flushPromises()
        expect(posted).toEqual([['/api/run/undo', {}]])
        wrapper.unmount()
    })
})
