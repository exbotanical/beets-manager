import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import ReviewView from '../../src/views/ReviewView.vue'
import { serveApi } from '../support/api'
import { SilentEventSource } from '../support/events'
import { jobDetail, jobSummary, queueView, readyRelease } from '../support/views'

import type { QueueView } from '../../src/api/generated/types.gen'

const RELEASES = [
    readyRelease('a', {
        choice: {
            category: 'Jazz',
            genres: ['Zeuhl', 'Krautrock'],
            replace: false,
        },
    }),
    readyRelease('b', { section: 'failed', name: 'Cluster - Zuckerzeit' }),
    readyRelease('c', { name: 'Not selected' }),
]
const QUEUE = queueView({ jobs: RELEASES.map(release => jobSummary(release)) })

/** Answers `queue` and each job's detail; records each POST's path and body. */
function serving(queue: QueueView): [string, unknown][] {
    const details = new Map(
        RELEASES.map(release => [`/api/jobs/job-${release.id}`, jobDetail(release)]),
    )
    return serveApi(path => (path === '/api/queue' ? queue : details.get(path)))
}

async function review(queue: QueueView = QUEUE) {
    const posted = serving(queue)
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

    it('names each job that is not ready by the label of its state', async () => {
        const [ready, waiting] = RELEASES
        const jobs = [
            ...(ready ? [jobSummary(ready)] : []),
            ...(waiting ? [jobSummary(waiting, { state: 'import_queued' })] : []),
        ]
        const { wrapper } = await review(queueView({ jobs }))
        expect(wrapper.get('[data-test=unready]').text()).toBe(
            'Cluster - Zuckerzeit: waiting to import',
        )
    })

    it('sends one import for two presses of Import', async () => {
        const { wrapper, posted } = await review()
        const button = wrapper.get('[data-test=import-ready]')
        await button.trigger('click')
        await button.trigger('click')
        await flushPromises()
        expect(posted).toEqual([['/api/queue/import', { jobs: ['job-a'] }]])
    })
})
