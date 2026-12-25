import { afterEach, describe, expect, it } from 'vitest'

import { ApiError, configureClient } from '../../src/api/client'
import { client } from '../../src/api/generated/client.gen'
import { postClear } from '../../src/api/generated/sdk.gen'
import { setBase } from '../support/base'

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
        setBase(null)
    })

    it.each([
        [null, '/api/queue/clear'],
        ['/apps/beets-manager/', '/apps/beets-manager/api/queue/clear'],
    ])('sends a request below the base element %s: %s', async (href, path) => {
        setBase(href)
        const requests: Request[] = []
        configureClient()
        client.setConfig({
            fetch: async (input: RequestInfo | URL) => {
                requests.push(input instanceof Request ? input : new Request(input))
                return new Response('null', {
                    headers: { 'content-type': 'application/json' },
                })
            },
        })
        await postClear({ body: {}, throwOnError: true })
        expect(requests.map(request => new URL(request.url).pathname)).toEqual([path])
    })

    it('sends a JSON body as application/json', async () => {
        const { requests } = respond(202, null)
        await postClear({ body: {}, throwOnError: true })
        expect(requests.map(request => request.headers.get('content-type'))).toEqual([
            'application/json',
        ])
    })

    it('raises an ApiError with the status of a refused request', async () => {
        respond(409, { detail: 'no batch to undo' })
        const failed = await postClear({ body: {}, throwOnError: true }).catch(
            (error: unknown) => error,
        )
        expect(failed instanceof ApiError ? failed.status : failed).toBe(409)
    })

    it.each([
        ['not_ready', ['Drumming'], '1 release is not ready to import'],
        ['not_ready', ['Drumming', 'In C'], '2 releases are not ready to import'],
        ['not_cancellable', ['Drumming'], '1 release has begun importing or ended'],
        ['not_in_review', ['Drumming', 'In C'], '2 releases are not in review'],
        ['no_choice', ['Drumming'], '1 release has no category or genres to change'],
    ])(
        'counts the releases of a %s refusal, and keeps their names',
        async (kind, names, message) => {
            respond(409, { detail: { kind, names } })
            const failed = await postClear({ body: {}, throwOnError: true }).catch(
                (error: unknown) => error,
            )
            expect(
                failed instanceof ApiError ? [failed.message, failed.refusal] : failed,
            ).toEqual([message, { kind, names }])
        },
    )

    it('keeps no refusal of a body of another shape', async () => {
        respond(409, { detail: { kind: 'unknown', names: ['Drumming'] } })
        const failed = await postClear({ body: {}, throwOnError: true }).catch(
            (error: unknown) => error,
        )
        expect(failed instanceof ApiError ? failed.refusal : failed).toBeNull()
    })
})
