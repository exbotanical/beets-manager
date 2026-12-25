import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it } from 'vitest'

import { configureClient } from '../../../src/api/client'
import { client } from '../../../src/api/generated/client.gen'
import QueueByIdForm from '../../../src/components/release/QueueByIdForm.vue'

const JSON_HEADERS = { 'content-type': 'application/json' }

// The client raises an ApiError for an error status, as the app configures it.
configureClient()

/** Mounts the form; the server answers a POST with `status` and `body`. */
function form(enabled: boolean, status: number, body: unknown) {
    const posted: unknown[] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            posted.push([new URL(request.url).pathname, await request.json()])
            return new Response(JSON.stringify(body), { status, headers: JSON_HEADERS })
        },
    })
    const wrapper = mount(QueueByIdForm, {
        props: { folder: 'a', sources: 'MusicBrainz', enabled },
        global: { plugins: [createPinia(), PiniaColada] },
    })
    return { wrapper, posted }
}

describe('QueueByIdForm', () => {
    it('queues the folder with the release ID that it is given', async () => {
        const { wrapper, posted } = form(true, 201, { jobs: [] })
        await wrapper.get('[data-test=queue-by-id-answer]').setValue('rel-1')
        await wrapper.get('form').trigger('submit')
        await flushPromises()
        expect([wrapper.get('label').text(), posted]).toEqual([
            'MusicBrainz release ID or URL',
            [['/api/queue', { folders: ['a'], release_id: 'rel-1' }]],
        ])
    })

    it('says why the server refused the release ID', async () => {
        const { wrapper } = form(true, 422, { detail: 'x is no MusicBrainz release ID' })
        await wrapper.get('[data-test=queue-by-id-answer]').setValue('x')
        await wrapper.get('form').trigger('submit')
        await flushPromises()
        expect(wrapper.get('[role=alert]').text()).toContain(
            'x is no MusicBrainz release ID',
        )
    })

    it('offers nothing for a folder that cannot be queued', () => {
        const { wrapper } = form(false, 201, { jobs: [] })
        expect([
            wrapper.get('[data-test=queue-by-id-answer]').attributes('disabled'),
            wrapper.get('[data-test=queue-by-id-submit]').attributes('disabled'),
        ]).toEqual(['', ''])
    })
})
