import { describe, expect, it } from 'vitest'

import { subscribeQueue } from '../../src/api/events'

import type { EventStream, LogLines, QueueProgress } from '../../src/api/events'

class FakeStream implements EventStream {
    closed = false
    private readonly listeners: [string, (event: MessageEvent) => void][] = []

    addEventListener(type: string, listener: (event: MessageEvent) => void): void {
        this.listeners.push([type, listener])
    }

    close(): void {
        this.closed = true
        this.listeners.length = 0
    }

    send(type: string, data: string): void {
        for (const [listened, listener] of this.listeners) {
            if (listened === type) {
                listener(new MessageEvent(type, { data }))
            }
        }
    }
}

// The progress payload as the server sends it, whose keys are snake_case.
const PROGRESS_TEXT =
    '{"jobs": [{"id": "a", "state": "importing", "place": null, "done": 1, "total": 2},' +
    ' {"id": "b", "state": "queued", "place": 1, "done": 0, "total": 0}]}'
const PROGRESS: unknown = JSON.parse(PROGRESS_TEXT)

function subscribed(stream: FakeStream): {
    versions: number[]
    progress: QueueProgress[]
    logs: LogLines[]
} {
    const versions: number[] = []
    const progress: QueueProgress[] = []
    const logs: LogLines[] = []
    subscribeQueue(
        {
            onVersion: version => versions.push(version),
            onProgress: view => progress.push(view),
            onLog: log => logs.push(log),
        },
        () => stream,
    )
    return { versions, progress, logs }
}

describe('subscribeQueue', () => {
    it.each([
        ['not JSON', '{'],
        ['another shape', PROGRESS_TEXT.replace('"done": 1', '"done": "1"')],
        ['of an unknown state', PROGRESS_TEXT.replace('"importing"', '"unknown"')],
        [
            'of a place that is no number',
            PROGRESS_TEXT.replace('"place": 1', '"place": "1"'),
        ],
    ])('ignores a progress payload that is %s', (_name, data) => {
        const stream = new FakeStream()
        const received = subscribed(stream)
        stream.send('progress', data)
        stream.send('progress', PROGRESS_TEXT)
        expect(received.progress).toEqual([PROGRESS])
    })

    it('stays open after each event, and closes once the subscription ends', () => {
        const stream = new FakeStream()
        const unsubscribe = subscribeQueue(
            {
                onVersion: () => undefined,
                onProgress: () => undefined,
                onLog: () => undefined,
            },
            () => stream,
        )
        stream.send('state', '4')
        const open = !stream.closed
        unsubscribe()
        expect([open, stream.closed]).toEqual([true, true])
    })

    it('passes on each version and log', () => {
        const stream = new FakeStream()
        const received = subscribed(stream)
        stream.send('state', '3')
        stream.send('log', JSON.stringify({ start: 0, lines: ['planning'] }))
        expect([received.versions, received.logs]).toEqual([
            [3],
            [{ start: 0, lines: ['planning'] }],
        ])
    })
})
