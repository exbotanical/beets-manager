import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { client } from '../../src/api/generated/client.gen'
import ReviewView from '../../src/views/ReviewView.vue'
import { SilentEventSource } from '../support/events'
import { jobView, queueView, readyRelease } from '../support/views'

const JSON_HEADERS = { 'content-type': 'application/json' }
const QUEUE = queueView({
    jobs: [
        jobView(
            readyRelease('a', {
                choice: {
                    category: 'Jazz',
                    genres: ['Zeuhl', 'Krautrock'],
                    replace: false,
                },
            }),
        ),
        jobView(readyRelease('b', { section: 'failed', name: 'Cluster - Zuckerzeit' })),
        jobView(readyRelease('c', { name: 'Not selected' })),
    ],
})

/** Answers GET /api/queue; records each POST's path and body. */
function serving(): [string, unknown][] {
    const posted: [string, unknown][] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
            const request = input instanceof Request ? input : new Request(input, init)
            const path = new URL(request.url).pathname
            if (request.method === 'POST') {
                const body: unknown = await request.json()
                posted.push([path, body])
                return new Response(null, { status: 204 })
            }
            return new Response(JSON.stringify(QUEUE), { headers: JSON_HEADERS })
        },
    })
    return posted
}

async function review() {
    const posted = serving()
    const router = createRouter({
        history: createMemoryHistory(),
        routes: [
            { path: '/', component: { template: '<p>home</p>' } },
            { path: '/review', component: ReviewView },
        ],
    })
    await router.push('/review?jobs=job-a,job-b')
    const wrapper = mount(ReviewView, {
        global: { plugins: [createPinia(), PiniaColada, router] },
    })
    await flushPromises()
    return { wrapper, posted, router }
}

describe('ReviewView', () => {
    beforeEach(() => {
        vi.stubGlobal('EventSource', SilentEventSource)
    })

    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('lists the selected ready jobs with their genres in order, and the others apart', async () => {
        const { wrapper } = await review()
        expect([
            wrapper.findAll('.review-item').map(item => item.attributes('data-test')),
            wrapper.get('[data-test=review-genres]').text(),
            wrapper.get('[data-test=unready]').text(),
            wrapper.get('[data-test=import-ready]').text(),
        ]).toEqual([
            ['review-a'],
            'Zeuhl, Krautrock',
            'Cluster - Zuckerzeit: failed',
            'Import 1 release into library',
        ])
    })

    it('queues the selected ready jobs alone for import, then returns home', async () => {
        const { wrapper, posted, router } = await review()
        await wrapper.get('[data-test=import-ready]').trigger('click')
        await flushPromises()
        expect([posted, router.currentRoute.value.path]).toEqual([
            [['/api/queue/import', { jobs: ['job-a'] }]],
            '/',
        ])
    })
})
