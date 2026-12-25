import { client } from '../../src/api/generated/client.gen'

const JSON_HEADERS = { 'content-type': 'application/json' }

/**
 * Answers each GET with the JSON that `answer` returns or resolves to for its path, or
 * 404 when that is undefined. Records each other request's path and body, and answers
 * it with the JSON that `respond` returns for its path, or 204 when that is undefined.
 */
export function serveApi(
    answer: (path: string) => Promise<unknown> | unknown,
    respond: (path: string) => unknown = () => undefined,
): [string, unknown][] {
    const sent: [string, unknown][] = []
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
            const request = input instanceof Request ? input : new Request(input, init)
            const path = new URL(request.url).pathname
            if (request.method !== 'GET') {
                const body: unknown = await request.json()
                sent.push([path, body])
                const response = respond(path)
                return response === undefined
                    ? new Response(null, { status: 204 })
                    : new Response(JSON.stringify(response), { headers: JSON_HEADERS })
            }
            const body: unknown = await answer(path)
            return body === undefined
                ? new Response(null, { status: 404 })
                : new Response(JSON.stringify(body), { headers: JSON_HEADERS })
        },
    })
    return sent
}
