import { basePath } from './base'

/** The states of a job of the import queue, as the server names them. */
export const JOB_STATES = [
    'queued',
    'hashing',
    'checking',
    'scanning',
    'looking_up',
    'preparing',
    'ready',
    'unidentified',
    'failed',
    'import_queued',
    'importing',
    'imported',
    'skipped',
    'error',
    'cancelled',
] as const

export type JobState = (typeof JOB_STATES)[number]

/** A job's state, its place in its lane, and its files done of its files in that state. */
export interface JobProgress {
    id: string
    state: JobState
    place: null | number
    done: number
    total: number
}

/** The progress of every job of the queue, as its `progress` events carry it. */
export interface QueueProgress {
    jobs: JobProgress[]
}

/** The lines of the queue's log from line `start` on, as its `log` events carry them. */
export interface LogLines {
    start: number
    lines: string[]
}

export interface QueueHandlers {
    onVersion: (version: number) => void
    onProgress: (progress: QueueProgress) => void
    onLog: (log: LogLines) => void
}

/** The part of an `EventSource` that a subscription uses. */
export interface EventStream {
    addEventListener: (type: string, listener: (event: MessageEvent) => void) => void
    close: () => void
}

const EVENTS_PATH = 'api/queue/events'

/**
 * Subscribes to the events of the import queue and returns the function that ends the
 * subscription. A payload of another shape than its event's is ignored; the browser
 * connects again after the stream drops.
 */
export function subscribeQueue(
    handlers: QueueHandlers,
    open: () => EventStream = () => new EventSource(`${basePath()}${EVENTS_PATH}`),
): () => void {
    const stream = open()
    stream.addEventListener('state', event => {
        const version = Number(dataOf(event))
        if (Number.isInteger(version)) {
            handlers.onVersion(version)
        }
    })
    stream.addEventListener('progress', event => {
        const value = parsed(dataOf(event))
        if (isQueueProgress(value)) {
            handlers.onProgress(value)
        }
    })
    stream.addEventListener('log', event => {
        const value = parsed(dataOf(event))
        if (isLogLines(value)) {
            handlers.onLog(value)
        }
    })
    return () => {
        stream.close()
    }
}

export function isQueueProgress(value: unknown): value is QueueProgress {
    return (
        typeof value === 'object' &&
        value !== null &&
        'jobs' in value &&
        Array.isArray(value.jobs) &&
        value.jobs.every(isJobProgress)
    )
}

const STATES: ReadonlySet<string> = new Set(JOB_STATES)

export function isJobState(value: string): value is JobState {
    return STATES.has(value)
}

export function isJobProgress(value: unknown): value is JobProgress {
    return (
        typeof value === 'object' &&
        value !== null &&
        'id' in value &&
        typeof value.id === 'string' &&
        'state' in value &&
        typeof value.state === 'string' &&
        isJobState(value.state) &&
        'place' in value &&
        (value.place === null || typeof value.place === 'number') &&
        'done' in value &&
        typeof value.done === 'number' &&
        'total' in value &&
        typeof value.total === 'number'
    )
}

export function isLogLines(value: unknown): value is LogLines {
    return (
        typeof value === 'object' &&
        value !== null &&
        'start' in value &&
        typeof value.start === 'number' &&
        'lines' in value &&
        Array.isArray(value.lines) &&
        value.lines.every((line: unknown) => typeof line === 'string')
    )
}

function dataOf(event: MessageEvent): unknown {
    const data: unknown = event.data
    return data
}

function parsed(data: unknown): unknown {
    if (typeof data !== 'string') {
        return undefined
    }
    try {
        const value: unknown = JSON.parse(data)
        return value
    } catch {
        return undefined
    }
}
