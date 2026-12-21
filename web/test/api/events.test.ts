import { describe, expect, it } from 'vitest'

import { subscribeRun } from '../../src/api/events'

import type { EventStream, LogLines, ProgressView } from '../../src/api/events'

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
    '{"phase": "album 1/1: copying and tagging", "unit": "files", "files_done": 1,' +
    ' "files_total": 2, "bytes_done": 10, "bytes_total": 20, "oldest": null,' +
    ' "oldest_age_seconds": 0, "releases": [{"id": "a", "stage": "importing",' +
    ' "done": 1, "total": 2}]}'
const PROGRESS: unknown = JSON.parse(PROGRESS_TEXT)

function subscribed(stream: FakeStream): {
    versions: number[]
    progress: ProgressView[]
    logs: LogLines[]
    ends: number[]
} {
    const versions: number[] = []
    const progress: ProgressView[] = []
    const logs: LogLines[] = []
    const ends: number[] = []
    subscribeRun(
        {
            onVersion: version => versions.push(version),
            onProgress: view => progress.push(view),
            onLog: log => logs.push(log),
            onEnd: () => ends.push(1),
        },
        () => stream,
    )
    return { versions, progress, logs, ends }
}

describe('subscribeRun', () => {
    it.each([
        ['not JSON', '{'],
        ['another shape', PROGRESS_TEXT.replace('"files_done": 1', '"files_done": "1"')],
        ['of an unknown stage', PROGRESS_TEXT.replace('"importing"', '"unknown"')],
    ])('ignores a progress payload that is %s', (_name, data) => {
        const stream = new FakeStream()
        const received = subscribed(stream)
        stream.send('progress', data)
        stream.send('progress', PROGRESS_TEXT)
        expect(received.progress).toEqual([PROGRESS])
    })

    it.each([
        ['end', 'finished', true],
        ['end', 'cancelled', true],
        ['state', '4', false],
    ])('after a %s event of %j, the stream is closed: %s', (type, data, closed) => {
        const stream = new FakeStream()
        subscribed(stream)
        stream.send(type, data)
        expect(stream.closed).toBe(closed)
    })

    it('passes on the end of the run', () => {
        const stream = new FakeStream()
        const received = subscribed(stream)
        stream.send('end', 'finished')
        expect(received.ends).toEqual([1])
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
