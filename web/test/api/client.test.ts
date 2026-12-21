import { afterEach, describe, expect, it } from 'vitest'

import { ApiError, configureClient } from '../../src/api/client'
import { client } from '../../src/api/generated/client.gen'
import { postStop } from '../../src/api/generated/sdk.gen'

const ORIGIN = 'http://127.0.0.1:8338'

function respond(status: number, body: unknown): { requests: Request[] } {
    const requests: Request[] = []
    configureClient()
    client.setConfig({
        baseUrl: ORIGIN,
        fetch: async (input: RequestInfo | URL) => {
            const request = input instanceof Request ? input : new Request(input)
            requests.push(request)
            return new Response(JSON.stringify(body), {
                status,
                headers: { 'content-type': 'application/json' },
            })
        },
    })
    return { requests }
}

describe('the API client', () => {
    afterEach(() => {
        client.interceptors.error.clear()
    })

    it('sends a JSON body as application/json', async () => {
        const { requests } = respond(202, null)
        await postStop({ body: {}, throwOnError: true })
        expect(requests.map(request => request.headers.get('content-type'))).toEqual([
            'application/json',
        ])
    })

    it('raises an ApiError with the status of a refused request', async () => {
        respond(409, { detail: 'the run is finished' })
        const failed = await postStop({ body: {}, throwOnError: true }).catch(
            (error: unknown) => error,
        )
        expect(failed instanceof ApiError ? failed.status : failed).toBe(409)
    })
})
