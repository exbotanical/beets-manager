import { basePath } from './base'
import { client } from './generated/client.gen'
import { isRefusedJobs, refusalText } from './refusals'

import type { RefusedJobsView } from './generated/types.gen'

/**
 * An HTTP error of the API, with the server's `detail`, the body it came in, and the
 * jobs whose state refused the request, when it names them.
 */
export class ApiError extends Error {
    readonly status: number
    readonly body: unknown
    readonly refusal: null | RefusedJobsView

    constructor(status: number, message: string, body: unknown) {
        super(message)
        this.name = 'ApiError'
        this.status = status
        this.body = body
        this.refusal = refusalOf(body)
    }
}

/**
 * Returns the `detail` of an error body: FastAPI's text, its validation messages, or
 * a sentence that counts the jobs that refused the request.
 */
export function detailOf(body: unknown, fallback: string): string {
    if (typeof body === 'string' && body) {
        return body
    }
    if (typeof body !== 'object' || body === null || !('detail' in body)) {
        return fallback
    }
    const { detail } = body
    if (typeof detail === 'string') {
        return detail
    }
    if (isRefusedJobs(detail)) {
        return refusalText(detail)
    }
    if (Array.isArray(detail)) {
        return detail.map((item: unknown) => messageOf(item)).join('\n')
    }
    return fallback
}

/** Sends every request below this page's base URL and raises an `ApiError` for an error status. */
export function configureClient(): void {
    client.setConfig({ baseUrl: basePath() })
    client.interceptors.error.use(
        (error, response) =>
            new ApiError(
                response?.status ?? 0,
                detailOf(error, response?.statusText ?? 'no response'),
                error,
            ),
    )
}

function refusalOf(body: unknown): null | RefusedJobsView {
    return typeof body === 'object' &&
        body !== null &&
        'detail' in body &&
        isRefusedJobs(body.detail)
        ? body.detail
        : null
}

function messageOf(item: unknown): string {
    return typeof item === 'object' &&
        item !== null &&
        'msg' in item &&
        typeof item.msg === 'string'
        ? item.msg
        : String(item)
}
