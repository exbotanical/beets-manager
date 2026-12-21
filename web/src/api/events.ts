/** The stages of a release of a run, as the server names them. */
export const RELEASE_STAGES = [
    'queued',
    'hashing',
    'checking',
    'scanning',
    'looking_up',
    'preparing',
    'planned',
    'importing',
    'imported',
    'skipped',
    'error',
] as const

export type ReleaseStage = (typeof RELEASE_STAGES)[number]

/** A release's stage, and its files done of its files in that stage. */
export interface ReleaseProgress {
    id: string
    stage: ReleaseStage
    done: number
    total: number
}

/** The progress of a run's current phase, as its `progress` events carry it. */
export interface ProgressView {
    phase: string
    unit: string
    files_done: number
    files_total: number
    bytes_done: number
    bytes_total: number
    oldest: null | string
    oldest_age_seconds: number
    releases: ReleaseProgress[]
}

/** The lines of a run's log from line `start` on, as its `log` events carry them. */
export interface LogLines {
    start: number
    lines: string[]
}

export interface RunHandlers {
    onVersion: (version: number) => void
    onProgress: (progress: ProgressView) => void
    onLog: (log: LogLines) => void
    onEnd: () => void
}

/** The part of an `EventSource` that a subscription uses. */
export interface EventStream {
    addEventListener: (type: string, listener: (event: MessageEvent) => void) => void
    close: () => void
}

const EVENTS_URL = '/api/run/events'

/**
 * Subscribes to the events of the current run and returns the function that ends the
 * subscription. A payload of another shape than its event's is ignored. The `end`
 * event, which the server sends once the run is finished or cancelled, reaches
 * `onEnd` and closes the stream, so that the browser does not connect again.
 */
export function subscribeRun(
    handlers: RunHandlers,
    open: () => EventStream = () => new EventSource(EVENTS_URL),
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
        if (isProgressView(value)) {
            handlers.onProgress(value)
        }
    })
    stream.addEventListener('log', event => {
        const value = parsed(dataOf(event))
        if (isLogLines(value)) {
            handlers.onLog(value)
        }
    })
    stream.addEventListener('end', () => {
        handlers.onEnd()
        stream.close()
    })
    return () => {
        stream.close()
    }
}

export function isProgressView(value: unknown): value is ProgressView {
    return (
        typeof value === 'object' &&
        value !== null &&
        'phase' in value &&
        typeof value.phase === 'string' &&
        'unit' in value &&
        typeof value.unit === 'string' &&
        'files_done' in value &&
        typeof value.files_done === 'number' &&
        'files_total' in value &&
        typeof value.files_total === 'number' &&
        'bytes_done' in value &&
        typeof value.bytes_done === 'number' &&
        'bytes_total' in value &&
        typeof value.bytes_total === 'number' &&
        'oldest' in value &&
        (value.oldest === null || typeof value.oldest === 'string') &&
        'oldest_age_seconds' in value &&
        typeof value.oldest_age_seconds === 'number' &&
        'releases' in value &&
        Array.isArray(value.releases) &&
        value.releases.every(isReleaseProgress)
    )
}

const STAGES: ReadonlySet<string> = new Set(RELEASE_STAGES)

export function isReleaseStage(value: string): value is ReleaseStage {
    return STAGES.has(value)
}

export function isReleaseProgress(value: unknown): value is ReleaseProgress {
    return (
        typeof value === 'object' &&
        value !== null &&
        'id' in value &&
        typeof value.id === 'string' &&
        'stage' in value &&
        typeof value.stage === 'string' &&
        isReleaseStage(value.stage) &&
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
