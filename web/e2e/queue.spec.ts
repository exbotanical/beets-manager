import { badge, expectPlanned, PLANNING_MS, reviewSelected, row } from './app.ts'
import { expect, test } from './fixtures.ts'
import {
    IMPORTABLE,
    OVERRIDABLE,
    READY,
    REPLACING,
    UNDECODABLE,
    WARNED,
} from './names.ts'

import type { E2eServer } from './server.ts'
import type { Locator, Page } from '@playwright/test'

function place(page: Page, name: string): Locator {
    return row(page, name).locator('[data-test^=place-]')
}

/** Selects the rows of `names` and queues their folders with Import selected. */
async function enqueue(page: Page, names: readonly string[]): Promise<void> {
    for (const name of names) {
        await row(page, name).getByRole('checkbox').check()
    }
    await page.getByTestId('import-selected').click()
    for (const name of names) {
        await row(page, name).getByRole('checkbox').uncheck()
    }
}

/** Opens the home view of a server whose one worker plans one job at a time. */
async function oneWorker(
    page: Page,
    launchServer: (config?: readonly string[]) => Promise<E2eServer>,
): Promise<E2eServer> {
    const server = await launchServer(['resources.workers = 1'])
    await page.goto(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    return server
}

test('more folders queue behind the jobs that plan, each with its place', async ({
    page,
    launchServer,
}) => {
    const server = await oneWorker(page, launchServer)
    await server.setGate('hashing', true)
    await enqueue(page, [READY, WARNED])
    await expect(badge(page, READY)).toHaveText('hashing')
    await expect(place(page, WARNED)).toHaveText('#1')
    await enqueue(page, [REPLACING])
    await expect(badge(page, REPLACING)).toHaveText('queued')
    await expect(place(page, REPLACING)).toHaveText('#2')
    await server.setGate('hashing', false)
    await expectPlanned(page, [READY, WARNED, REPLACING])
})

test('Cancel selected cancels one job and the others go on', async ({
    page,
    launchServer,
}) => {
    const server = await oneWorker(page, launchServer)
    await server.setGate('hashing', true)
    // The jobs queue in the table's order: Different Trains, Drumming, Music for 18.
    await enqueue(page, [READY, WARNED, REPLACING])
    await expect(badge(page, REPLACING)).toHaveText('hashing')
    await expect(place(page, WARNED)).toHaveText('#2')
    await row(page, READY).getByRole('checkbox').check()
    await page.getByTestId('cancel-selected').click()
    await expect(badge(page, READY)).toHaveText('cancelled')
    await expect(place(page, WARNED)).toHaveText('#1')
    await server.setGate('hashing', false)
    await expectPlanned(page, [REPLACING, WARNED])
    await expect(badge(page, READY)).toHaveText('cancelled')
})

test('a ready job imports while another still looks up and a third waits', async ({
    page,
    launchServer,
}) => {
    const server = await oneWorker(page, launchServer)
    await enqueue(page, [READY])
    await expectPlanned(page, [READY])
    await server.setGate('looking up releases', true)
    // Different Trains comes first in the table, so its job plans first.
    await enqueue(page, [WARNED, REPLACING])
    await expect(badge(page, REPLACING)).toHaveText('looking up')
    await reviewSelected(page, [READY])
    await page.getByTestId('import-ready').click()
    await expect(badge(page, READY)).toHaveText('imported', { timeout: PLANNING_MS })
    await expect(badge(page, REPLACING)).toHaveText('looking up')
    await expect(badge(page, WARNED)).toHaveText('queued')
    await server.setGate('looking up releases', false)
    await expectPlanned(page, [WARNED, REPLACING])
})

test('Cancel all cancels the planning and the queued jobs alike', async ({
    page,
    launchServer,
}) => {
    const server = await oneWorker(page, launchServer)
    await server.setGate('checking', true)
    await page.getByTestId('import-all').click()
    await expect(badge(page, IMPORTABLE[0] ?? '')).toHaveText('checking')
    await page.getByTestId('cancel-all').click()
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText('cancelled')
    }
    await expect(page.getByTestId('cancel-all')).toBeDisabled()
    await expect(page.getByTestId('import-all')).toBeEnabled()
})

test('a click on a name after Apply replaces the bulk editor with its detail', async ({
    page,
    server,
}) => {
    await page.goto(server.url('/'))
    await enqueue(page, [READY, UNDECODABLE, OVERRIDABLE])
    await expectPlanned(page, [READY, UNDECODABLE, OVERRIDABLE])
    await row(page, READY).getByRole('checkbox').check()
    await row(page, UNDECODABLE).getByRole('checkbox').check()
    const editor = page.getByTestId('bulk-editor')
    const category = editor.getByTestId('bulk-category').getByLabel('Category')
    await category.fill('Kosmische')
    await category.press('Enter')
    await editor.getByTestId('bulk-apply').click()
    await expect(editor.getByTestId('bulk-pending')).toHaveCount(0)
    await row(page, OVERRIDABLE).locator('button.link').click()
    const detail = page.getByRole('complementary', { name: 'Release detail' })
    await expect(detail.locator('.detail-title .name')).toHaveText(OVERRIDABLE)
    await expect(editor).toHaveCount(0)
    await expect(row(page, READY).getByRole('checkbox')).toBeChecked()
    await page.getByTestId('bulk-edit').click()
    await expect(editor).toBeVisible()
})
