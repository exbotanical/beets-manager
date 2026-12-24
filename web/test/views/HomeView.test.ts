import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { client } from '../../src/api/generated/client.gen'
import HomeView from '../../src/views/HomeView.vue'
import { SilentEventSource } from '../support/events'
import {
    folderDetail,
    folderRow,
    jobView,
    queueView,
    readyRelease,
} from '../support/views'

import type { FolderList, QueueView } from '../../src/api/generated/types.gen'

const JSON_HEADERS = { 'content-type': 'application/json' }
const FOLDERS: FolderList = {
    folder: '/downloads',
    rows: [
        folderRow('a', { name: 'Steve Reich - Drumming' }),
        folderRow('b', { name: 'Terry Riley - In C', state: 'accepted' }),
        folderRow('c', { name: 'Cluster - Zuckerzeit' }),
    ],
}
const PLANNING: QueueView = queueView({
    jobs: [jobView(readyRelease('a', { section: 'planning' }), { place: 2 })],
})
const REVIEWING: QueueView = queueView({
    jobs: [
        jobView(readyRelease('a', { name: 'Steve Reich - Drumming' })),
        jobView(readyRelease('c', { name: 'Cluster - Zuckerzeit' })),
    ],
})

/** Answers the folders, the queue, and each folder's detail as the server would. */
function serving(queue: QueueView): void {
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            const path = new URL(request.url).pathname
            const body =
                path === '/api/folders'
                    ? FOLDERS
                    : path === '/api/queue'
                      ? queue
                      : folderDetail(path.split('/').at(-1) ?? '')
            return new Response(JSON.stringify(body), { headers: JSON_HEADERS })
        },
    })
}

async function home(queue: QueueView) {
    serving(queue)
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
        ]).toEqual(['queued', '#2', 'accepted'])
        wrapper.unmount()
    })

    it('replaces the bulk editor with the detail of a clicked name, and Edit brings it back', async () => {
        const wrapper = await home(REVIEWING)
        await wrapper.get('[data-test=select-a]').trigger('click')
        await wrapper.get('[data-test=select-c]').trigger('click')
        const editing = pane()
        await wrapper.get('[data-test=name-c]').trigger('click')
        await flushPromises()
        const detail = pane()
        await wrapper.get('[data-test=bulk-edit]').trigger('click')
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
})
