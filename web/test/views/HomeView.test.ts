import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { client } from '../../src/api/generated/client.gen'
import HomeView from '../../src/views/HomeView.vue'
import { folderRow, readyRelease, runView } from '../support/views'

import type { FolderList, RunView } from '../../src/api/generated/types.gen'

const JSON_HEADERS = { 'content-type': 'application/json' }
const FOLDERS: FolderList = {
    folder: '/downloads',
    rows: [
        folderRow('a', { name: 'Steve Reich - Drumming' }),
        folderRow('b', { name: 'Terry Riley - In C', state: 'accepted' }),
    ],
}
const PLANNING: RunView = runView({
    phase: 'planning',
    releases: [readyRelease('a', { section: 'planning' })],
})

/** An event stream that sends nothing, in place of the browser's `EventSource`. */
class SilentEventSource {
    readonly types: string[] = []
    closed = false

    addEventListener(type: string): void {
        this.types.push(type)
    }

    close(): void {
        this.closed = true
    }
}

/** Answers GET /api/folders and GET /api/run as the server would. */
function serving(): void {
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            const path = new URL(request.url).pathname
            const body = path === '/api/folders' ? FOLDERS : PLANNING
            return new Response(JSON.stringify(body), {
                headers: JSON_HEADERS,
            })
        },
    })
}

describe('HomeView', () => {
    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('shows the run state of the run rows and the folder state of the others', async () => {
        vi.stubGlobal('EventSource', SilentEventSource)
        serving()
        const router = createRouter({
            history: createMemoryHistory(),
            routes: [{ path: '/', component: HomeView }],
        })
        const wrapper = mount(HomeView, {
            global: { plugins: [createPinia(), PiniaColada, router] },
        })
        await flushPromises()
        expect([
            wrapper.get('[data-test=state-a]').text(),
            wrapper.get('[data-test=state-b]').text(),
            wrapper.text().includes('Open the run'),
        ]).toEqual(['queued', 'accepted', false])
        wrapper.unmount()
    })
})
