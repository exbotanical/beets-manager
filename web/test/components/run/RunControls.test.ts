import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { client } from '../../../src/api/generated/client.gen'
import RunControls from '../../../src/components/run/RunControls.vue'
import { runView } from '../../support/views'

const JSON_HEADERS = { 'content-type': 'application/json' }

/** Accepts every POST; returns the path of each. */
function posting(): string[] {
    const posted: string[] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            posted.push(new URL(request.url).pathname)
            return new Response('null', { status: 202, headers: JSON_HEADERS })
        },
    })
    return posted
}

describe('RunControls', () => {
    it('stops the run on the first press and aborts it on the second', async () => {
        const view = runView({ phase: 'planning' })
        const posted = posting()
        const wrapper = mount(RunControls, { props: { view, progress: null } })
        const button = wrapper.get('[data-test=stop]')
        const labels = [button.text()]
        await button.trigger('click')
        await flushPromises()
        labels.push(button.text())
        await button.trigger('click')
        await flushPromises()
        expect([labels, posted]).toEqual([
            ['Stop', 'Abort'],
            ['/api/run/stop', '/api/run/stop'],
        ])
    })
})
