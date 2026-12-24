import { PiniaColada } from '@pinia/colada'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'

import { client } from '../../src/api/generated/client.gen'
import { useQueueStore } from '../../src/stores/queue'

import type { EventStream } from '../../src/api/events'

// A queue view as the server sends it, whose keys are snake_case.
const QUEUE =
    '{"version": 0, "jobs": [], "sources": "FakeSource", "manual": false,' +
    ' "genre_options": [], "category_options": [], "added_genres": [], "undo": null}'

function serving(): { fetched: string[] } {
    const fetched: string[] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            fetched.push(new URL(request.url).pathname)
            return new Response(QUEUE, {
                headers: { 'content-type': 'application/json' },
            })
        },
    })
    return { fetched }
}

async function settled(): Promise<void> {
    await new Promise(resolve => {
        setTimeout(resolve, 0)
    })
}

const SILENT: EventStream = {
    addEventListener: () => undefined,
    close: () => undefined,
}

/** The browser's `EventSource`, as a stream whose events the test sends. */
class FakeEventSource {
    static opened: FakeEventSource[] = []
    readonly listeners = new Map<string, (event: MessageEvent) => void>()
    closed = false

    constructor() {
        FakeEventSource.opened.push(this)
    }

    addEventListener(type: string, listener: (event: MessageEvent) => void): void {
        this.listeners.set(type, listener)
    }

    close(): void {
        this.closed = true
    }

    send(type: string, data: string): void {
        this.listeners.get(type)?.(new MessageEvent(type, { data }))
    }
}

function store(): ReturnType<typeof useQueueStore> {
    const app = createApp({})
    const pinia = createPinia()
    app.use(pinia)
    app.use(PiniaColada, {})
    setActivePinia(pinia)
    return app.runWithContext(() => useQueueStore())
}

describe('the queue store', () => {
    beforeEach(() => {
        FakeEventSource.opened = []
        vi.stubGlobal('EventSource', FakeEventSource)
    })

    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('follows the events of the queue, with no view mounted', async () => {
        const { fetched } = serving()
        store()
        await settled()
        const [stream] = FakeEventSource.opened
        const before = fetched.length
        stream?.send('state', '1')
        await settled()
        expect([
            FakeEventSource.opened.length,
            stream?.closed,
            fetched.length - before,
        ]).toEqual([1, false, 1])
    })

    it('counts the versions of each connection from the start', async () => {
        const { fetched } = serving()
        const queue = store()
        await settled()
        queue.onVersion(5)
        await settled()
        const before = fetched.length
        queue.connect(() => SILENT)
        queue.onVersion(0)
        await settled()
        expect([fetched.length - before, queue.version]).toEqual([1, 0])
    })

    it('fetches the queue again once per changed version, as after a restart', async () => {
        const { fetched } = serving()
        const queue = store()
        await settled()
        const before = fetched.length
        queue.onVersion(4)
        queue.onVersion(4)
        queue.onVersion(0)
        await settled()
        expect(fetched.length - before).toBe(2)
    })

    it('keeps the latest progress of each job', async () => {
        serving()
        const queue = store()
        await settled()
        const [stream] = FakeEventSource.opened
        const job = { id: 'a', state: 'hashing', place: null, done: 1, total: 2 }
        stream?.send('progress', JSON.stringify({ jobs: [job] }))
        stream?.send('progress', JSON.stringify({ jobs: [{ ...job, done: 2 }] }))
        expect(queue.progress.get('a')?.done).toBe(2)
    })
})
