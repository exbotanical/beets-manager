import { expectPlanned, row } from './app.ts'
import { expect, test } from './fixtures.ts'
import { READY } from './names.ts'

import type { E2eServer } from './server.ts'
import type { Locator, Page } from '@playwright/test'

const GENRES = ['Zeuhl', 'Krautrock', 'Ambient']
// How long the queue takes to arrive once the setup is done, as a large queue does.
const QUEUE_DELAY_MS = 1500

// Below 1100 px the detail is a sheet over the table; above, a pane beside it.
const VIEWPORTS = [
    { name: 'narrow', width: 900, height: 900 },
    { name: 'wide', width: 1440, height: 900 },
]

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null
}

async function json(page: Page, url: string): Promise<unknown> {
    const response = await page.request.get(url)
    const body: unknown = await response.json()
    return body
}

/** Returns the genres that the server stores for the job of `name`, in their order. */
async function storedGenres(
    page: Page,
    server: E2eServer,
    name: string,
): Promise<string[]> {
    const queue = await json(page, server.url('/api/queue'))
    const jobs: unknown[] = isRecord(queue) && Array.isArray(queue.jobs) ? queue.jobs : []
    const job = jobs.find(found => isRecord(found) && found.name === name)
    if (!isRecord(job) || typeof job.id !== 'string') {
        throw new Error(`the queue has no job of ${name}`)
    }
    const detail = await json(page, server.url(`/api/jobs/${job.id}`))
    const release = isRecord(detail) ? detail.release : null
    const choice = isRecord(release) ? release.choice : null
    if (!isRecord(choice) || !Array.isArray(choice.genres)) {
        throw new Error(`the job of ${name} has no choice`)
    }
    return choice.genres.map(String)
}

/** Queues READY, opens its detail, sets its genres to GENRES, and delays the queue. */
async function withGenres(page: Page, server: E2eServer): Promise<Locator> {
    await page.goto(server.url('/'))
    await row(page, READY).getByRole('checkbox').check()
    await page.getByTestId('import-selected').click()
    await expectPlanned(page, [READY])
    await row(page, READY).locator('button.link').click()
    const pane = page.locator('.detail-pane')
    const chips = pane.locator('.chips-input .chip')
    await expect(chips.first()).toBeVisible()
    for (let count = await chips.count(); count > 0; count -= 1) {
        await chips.first().locator('.chip-remove').click()
        await expect(chips).toHaveCount(count - 1)
    }
    for (const genre of GENRES) {
        await pane.getByLabel('Genres').fill(genre)
        await page.locator('.listbox .option', { hasText: genre }).click()
        await expect(chips.filter({ hasText: genre })).toHaveCount(1)
    }
    await expect.poll(async () => storedGenres(page, server, READY)).toEqual(GENRES)
    await page.route('**/api/queue', async route => {
        await new Promise(resolve => {
            setTimeout(resolve, QUEUE_DELAY_MS)
        })
        await route.continue()
    })
    return pane
}

for (const viewport of VIEWPORTS) {
    test.describe(`at a ${viewport.name} viewport`, () => {
        test.use({ viewport: { width: viewport.width, height: viewport.height } })

        test('two moves earlier, before the queue arrives, move a genre to the front', async ({
            page,
            server,
        }) => {
            const pane = await withGenres(page, server)
            const earlier = pane.getByRole('button', { name: 'Move Ambient earlier' })
            await earlier.click()
            await earlier.click()
            await expect(pane.locator('.chips-input .chip')).toHaveText([
                /^Ambient/,
                /^Zeuhl/,
                /^Krautrock/,
            ])
            await expect
                .poll(async () => storedGenres(page, server, READY))
                .toEqual(['Ambient', 'Zeuhl', 'Krautrock'])
        })

        test('a dragged genre moves to where it is dropped, and the server stores it', async ({
            page,
            server,
        }) => {
            const pane = await withGenres(page, server)
            const chips = pane.locator('.chips-input .chip')
            // A press on a chip's buttons starts no drag, so the drag starts on its name.
            await chips
                .getByText('Ambient', { exact: true })
                .dragTo(chips.getByText('Zeuhl', { exact: true }))
            await expect(chips).toHaveText([/^Ambient/, /^Zeuhl/, /^Krautrock/])
            await expect
                .poll(async () => storedGenres(page, server, READY))
                .toEqual(['Ambient', 'Zeuhl', 'Krautrock'])
        })
    })
}
