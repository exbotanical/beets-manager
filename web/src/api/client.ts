import { basePath } from './base'
import { client } from './generated/client.gen'

/** An HTTP error of the API, with the server's `detail` and the body it came in. */
export class ApiError extends Error {
    readonly status: number
    readonly body: unknown

    constructor(status: number, message: string, body: unknown) {
        super(message)
        this.name = 'ApiError'
        this.status = status
        this.body = body
    }
}

/** Returns the `detail` of an error body: FastAPI's text, or its validation messages. */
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

function messageOf(item: unknown): string {
    return typeof item === 'object' &&
        item !== null &&
        'msg' in item &&
        typeof item.msg === 'string'
        ? item.msg
        : String(item)
}
