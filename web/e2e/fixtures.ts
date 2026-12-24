import { test as base } from '@playwright/test'

import { startPrefixProxy } from './proxy.ts'
import { startServer } from './server.ts'

import type { E2eServer } from './server.ts'
import type { Page } from '@playwright/test'

// The app's address through the proxy of `proxiedPage`: web.host, on port 80.
export const PROXIED_ORIGIN = 'http://beets-manager'
export const PREFIX = '/apps/beets-manager'

interface Fixtures {
    // Starts a server with each line of `config` in its config.toml.
    launchServer: (config?: readonly string[]) => Promise<E2eServer>
    server: E2eServer
    // A page whose browser context reaches `server` at PROXIED_ORIGIN below PREFIX.
    proxiedPage: Page
}

export const test = base.extend<Fixtures>({
    launchServer: async ({ request }, use, testInfo) => {
        const stops: (() => Promise<string>)[] = []
        await use(async (config = []) =>
            startServer(config, request, stop => stops.push(stop)),
        )
        const logs = await Promise.all(stops.map(async stop => stop()))
        if (testInfo.status !== testInfo.expectedStatus) {
            await Promise.all(
                logs.map(async log =>
                    testInfo.attach('server.log', {
                        body: log,
                        contentType: 'text/plain',
                    }),
                ),
            )
        }
    },
    server: async ({ launchServer }, use) => {
        await use(await launchServer())
    },
    proxiedPage: async ({ browser, server }, use) => {
        const proxy = await startPrefixProxy(server.origin, PREFIX)
        const context = await browser.newContext({ proxy: { server: proxy.server } })
        await use(await context.newPage())
        await context.close()
        await proxy.stop()
    },
})

export { expect } from '@playwright/test'
