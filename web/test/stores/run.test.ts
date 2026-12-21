import { PiniaColada } from '@pinia/colada'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'

import { client } from '../../src/api/generated/client.gen'
import { useRunStore } from '../../src/stores/run'

import type { EventStream } from '../../src/api/events'

// A run view as the server sends it, whose keys are snake_case.
const RUN =
    '{"id": "run", "phase": "reviewing", "error": null, "sources": "FakeSource",' +
    ' "manual": false, "releases": [], "genre_options": [], "category_options": [],' +
    ' "added_genres": [], "summary": null}'

function serving(): { fetched: string[] } {
    const fetched: string[] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            fetched.push(new URL(request.url).pathname)
            return new Response(RUN, { headers: { 'content-type': 'application/json' } })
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

function store(): ReturnType<typeof useRunStore> {
    const app = createApp({})
    const pinia = createPinia()
    app.use(pinia)
    app.use(PiniaColada, {})
    setActivePinia(pinia)
    return app.runWithContext(() => useRunStore())
}

describe('the run store', () => {
    beforeEach(() => {
        FakeEventSource.opened = []
        vi.stubGlobal('EventSource', FakeEventSource)
    })

    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('follows the events of the run it fetched, with no view mounted', async () => {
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
        const runs = store()
        await settled()
        runs.onVersion(5)
        await settled()
        const before = fetched.length
        runs.connect(() => SILENT)
        runs.onVersion(0)
        await settled()
        expect([fetched.length - before, runs.version]).toEqual([1, 0])
    })

    it('fetches the run again once per new version', async () => {
        const { fetched } = serving()
        const runs = store()
        await settled()
        const before = fetched.length
        runs.onVersion(1)
        runs.onVersion(1)
        runs.onVersion(0)
        await settled()
        expect(fetched.length - before).toBe(1)
    })
})
