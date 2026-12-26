import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { configureClient } from '../../src/api/client'
import HomeView from '../../src/views/HomeView.vue'
import { serveApi } from '../support/api'
import { SilentEventSource } from '../support/events'
import {
    folderDetail,
    folderRow,
    jobDetail,
    jobSummary,
    queueView,
    readyRelease,
} from '../support/views'

import type {
    EnqueueResult,
    FolderList,
    QueueView,
} from '../../src/api/generated/types.gen'

const FOLDERS: FolderList = {
    folder: '/downloads',
    rows: [
        folderRow('a', { name: 'Steve Reich - Drumming' }),
        folderRow('b', { name: 'Terry Riley - In C', state: 'accepted' }),
        folderRow('c', { name: 'Cluster - Zuckerzeit' }),
    ],
}
const PLANNING: QueueView = queueView({
    jobs: [jobSummary(readyRelease('a', { section: 'planning' }), { place: 2 })],
})
const RELEASES = [
    readyRelease('a', { name: 'Steve Reich - Drumming' }),
    readyRelease('c', { name: 'Cluster - Zuckerzeit' }),
]
const REVIEWING: QueueView = queueView({
    jobs: RELEASES.map(release => jobSummary(release)),
})

// The POSTs that the page sent, in order.
let sent: [string, unknown][] = []

/**
 * Answers the folders, the queue, each job's detail, and each folder's detail, and
 * each POST as `answer` does.
 */
function serving(
    queue: Promise<QueueView> | QueueView,
    answer: (path: string) => unknown = respond,
): void {
    const details = new Map(
        RELEASES.map(release => [`/api/jobs/job-${release.id}`, jobDetail(release)]),
    )
    sent = serveApi(async path => {
        if (path === '/api/folders') {
            return FOLDERS
        }
        if (path === '/api/queue') {
            return queue
        }
        return details.get(path) ?? folderDetail(path.split('/').at(-1) ?? '')
    }, answer)
}

// The answer to a request to queue folders: one queued, and one skipped.
function respond(path: string): EnqueueResult | undefined {
    return path === '/api/queue'
        ? { jobs: ['job-b'], skipped: [{ id: 'a', name: 'Steve Reich - Drumming' }] }
        : undefined
}

async function home(
    queue: Promise<QueueView> | QueueView,
    answer: (path: string) => unknown = respond,
) {
    serving(queue, answer)
    const router = createRouter({
        history: createMemoryHistory(),
        routes: [{ path: '/', component: HomeView }],
    })
    const wrapper = mount(HomeView, {
        global: { plugins: [createPinia(), PiniaColada, router] },
        attachTo: document.body,
    })
    await flushPromises()
    return wrapper
}

// The pane is a sheet in the test's viewport, which a portal puts in the body.
function pane(): string {
    if (document.querySelector('[data-test=bulk-editor]') !== null) {
        return 'bulk editor'
    }
    const card = document.querySelector<HTMLElement>('article.detail')
    return card?.dataset.test ?? 'closed'
}

// The client raises an ApiError for an error status, as the app configures it.
configureClient()

// The refusal of a cancel whose job began importing.
function refusing(path: string): Response | undefined {
    return path === '/api/queue/cancel'
        ? new Response(
              JSON.stringify({
                  detail: { kind: 'not_cancellable', names: ['Steve Reich - Drumming'] },
              }),
              { status: 409, headers: { 'content-type': 'application/json' } },
          )
        : undefined
}

describe('HomeView', () => {
    beforeEach(() => {
        vi.stubGlobal('EventSource', SilentEventSource)
    })

    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it("shows each job's state and place, and the folder state of the others", async () => {
        const wrapper = await home(PLANNING)
        expect([
            wrapper.get('[data-test=state-a]').text(),
            wrapper.get('[data-test=place-a]').text(),
            wrapper.get('[data-test=state-b]').text(),
        ]).toEqual(['queued', '#2', 'checked'])
        wrapper.unmount()
    })

    it("shows no folder state in place of a job's until the queue loads", async () => {
        const gate: { open?: (queue: QueueView) => void } = {}
        const promise = new Promise<QueueView>(done => {
            gate.open = done
        })
        const wrapper = await home(promise)
        const loading = [
            wrapper.get('[data-test=state-a]').attributes('role'),
            wrapper.get('[data-test=state-b]').text(),
        ]
        gate.open?.(PLANNING)
        await flushPromises()
        expect([loading, wrapper.get('[data-test=state-a]').text()]).toEqual([
            ['status', ''],
            'queued',
        ])
        wrapper.unmount()
    })

    it('says how many folders a request queued, and lists the skipped ones', async () => {
        const wrapper = await home(REVIEWING)
        await wrapper.get('[data-test=import-all]').trigger('click')
        await flushPromises()
        await wrapper.get('[data-test=skipped-names]').trigger('click')
        expect([
            wrapper.get('[data-test=enqueue-notice] p').text(),
            wrapper.findAll('.names-list li').map(item => item.text()),
        ]).toEqual(['Queued 1 folder; 1 was already queued', ['Steve Reich - Drumming']])
        wrapper.unmount()
    })

    it('keeps the queue buttons disabled, and says why, until the queue loads', async () => {
        const wrapper = await home(
            new Promise<QueueView>(() => {
                // The queue never answers.
            }),
        )
        expect([
            wrapper.get('[data-test=import-all]').attributes('disabled'),
            wrapper.get('[data-test=import-all-reason]').text(),
            wrapper.get('[data-test=import-selected-reason]').text(),
        ]).toEqual([
            '',
            'The queue is loading; a folder can be queued once it has loaded.',
            'The queue is loading; a folder can be queued once it has loaded.',
        ])
        wrapper.unmount()
    })

    it('replaces the bulk editor with the detail of a clicked name, and Edit brings it back', async () => {
        const wrapper = await home(REVIEWING)
        await wrapper.get('[data-test=select-a]').trigger('click')
        await wrapper.get('[data-test=select-c]').trigger('click')
        await flushPromises()
        const editing = pane()
        await wrapper.get('[data-test=name-c]').trigger('click')
        await flushPromises()
        const detail = pane()
        await wrapper.get('[data-test=bulk-edit]').trigger('click')
        await flushPromises()
        expect([editing, detail, pane()]).toEqual([
            'bulk editor',
            'card-c',
            'bulk editor',
        ])
        wrapper.unmount()
    })

    it('shows the folder card of a folder without a job', async () => {
        const wrapper = await home(REVIEWING)
        await wrapper.get('[data-test=name-b]').trigger('click')
        await flushPromises()
        expect(pane()).toBe('folder-b')
        wrapper.unmount()
    })

    it('shows a refused cancel, with the names of the jobs that refused it', async () => {
        const wrapper = await home(REVIEWING, refusing)
        await wrapper.get('[data-test=cancel-all]').trigger('click')
        await flushPromises()
        await wrapper.get('[data-test=refused-names]').trigger('click')
        expect(wrapper.get('[data-test=request-error]').text()).toContain(
            'Steve Reich - Drumming',
        )
        wrapper.unmount()
    })

    it('sends one cancel for two presses of Cancel all', async () => {
        const wrapper = await home(REVIEWING)
        const cancel = wrapper.get('[data-test=cancel-all]')
        await cancel.trigger('click')
        await cancel.trigger('click')
        await flushPromises()
        expect(sent).toEqual([['/api/queue/cancel', { all: true }]])
        wrapper.unmount()
    })
})
