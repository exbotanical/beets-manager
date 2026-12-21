import { test as base } from '@playwright/test'

import { startServer } from './server.ts'

import type { E2eServer } from './server.ts'

interface Fixtures {
    // Starts a server with each line of `config` in its config.toml.
    launchServer: (config?: readonly string[]) => Promise<E2eServer>
    server: E2eServer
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
})

export { expect } from '@playwright/test'
