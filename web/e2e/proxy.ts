import { once } from 'node:events'
import { createServer, request } from 'node:http'

import type { IncomingMessage, ServerResponse } from 'node:http'

/** An HTTP proxy on 127.0.0.1 that serves the app below a path prefix. */
export interface PrefixProxy {
    // The proxy's address, for the proxy setting of a browser context.
    readonly server: string
    stop: () => Promise<void>
}

/**
 * Starts a proxy that forwards each request below `prefix` to `target` without the
 * prefix, with the request's Host header and the prefix in X-Forwarded-Prefix, and
 * answers any other request with 404. A browser context sends it every request.
 */
export async function startPrefixProxy(
    target: string,
    prefix: string,
): Promise<PrefixProxy> {
    const upstream = new URL(target)
    const proxy = createServer((incoming, outgoing) => {
        forward(incoming, outgoing, upstream, prefix)
    })
    proxy.listen(0, '127.0.0.1')
    await once(proxy, 'listening')
    const address = proxy.address()
    if (address === null || typeof address === 'string') {
        throw new Error('the proxy listens on no port')
    }
    return {
        server: `http://127.0.0.1:${String(address.port)}`,
        stop: async () => {
            const closed = once(proxy, 'close')
            proxy.close()
            // The event stream of each page stays open until its connection closes.
            proxy.closeAllConnections()
            await closed
        },
    }
}

function forward(
    incoming: IncomingMessage,
    outgoing: ServerResponse,
    upstream: URL,
    prefix: string,
): void {
    // A browser sends a proxy the absolute URL of each request.
    const url = new URL(incoming.url ?? '/', `http://${incoming.headers.host ?? ''}`)
    const path = withoutPrefix(url.pathname, prefix)
    if (path === undefined) {
        outgoing.writeHead(404).end()
        return
    }
    const forwarded = request(
        {
            host: upstream.hostname,
            port: upstream.port,
            method: incoming.method,
            path: `${path}${url.search}`,
            headers: { ...incoming.headers, 'x-forwarded-prefix': prefix },
        },
        response => {
            outgoing.writeHead(response.statusCode ?? 502, response.headers)
            response.pipe(outgoing)
        },
    )
    forwarded.on('error', () => outgoing.destroy())
    outgoing.on('close', () => forwarded.destroy())
    incoming.pipe(forwarded)
}

function withoutPrefix(pathname: string, prefix: string): string | undefined {
    return pathname.startsWith(`${prefix}/`) ? pathname.slice(prefix.length) : undefined
}
