import { rm } from 'node:fs/promises'
import path from 'node:path'

import {
    badge,
    expectLeft,
    expectPlanned,
    libraryAlbums,
    openDetail,
    PLANNING_MS,
    reviewSelected,
    row,
} from './app.ts'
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

/** Selects the rows of `names` and queues their folders with Queue selected. */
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
    await expectLeft(page, [READY])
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

test('the genres reach the imported album in the order set in its detail', async ({
    page,
    server,
}) => {
    await page.goto(server.url('/'))
    await enqueue(page, [READY])
    await expectPlanned(page, [READY])
    const pane = await openDetail(page, READY)
    const chips = pane.locator('.chips-input .chip')
    await expect(chips.first()).toBeVisible()
    for (let count = await chips.count(); count > 0; count -= 1) {
        const removed = page.waitForResponse(response =>
            response.url().endsWith('/choice'),
        )
        await chips.first().locator('.chip-remove').click()
        await removed
        await expect(chips).toHaveCount(count - 1)
    }
    for (const genre of ['Zeuhl', 'Krautrock']) {
        const added = page.waitForResponse(response => response.url().endsWith('/choice'))
        await pane.getByLabel('Genres').fill(genre)
        await page.locator('.listbox .option', { hasText: genre }).click()
        await added
        await expect(chips.filter({ hasText: genre })).toHaveCount(1)
    }
    const moved = page.waitForResponse(response => response.url().endsWith('/choice'))
    await pane.getByRole('button', { name: 'Move Krautrock earlier' }).click()
    await moved
    await expect(chips).toHaveText([/^Krautrock/, /^Zeuhl/])
    await reviewSelected(page, [READY])
    await expect(page.getByTestId('review-genres')).toHaveText('Krautrock, Zeuhl')
    await page.getByTestId('import-ready').click()
    await expectLeft(page, [READY])
    await expect
        .poll(
            async () =>
                (await libraryAlbums(page, server)).find(
                    album => album.album === 'Drumming',
                )?.genres,
            { timeout: PLANNING_MS },
        )
        .toEqual(['Krautrock', 'Zeuhl'])
})

test('each file of Show all changes starts collapsed, and Expand all and Collapse all toggle them', async ({
    page,
    server,
}) => {
    await page.goto(server.url('/'))
    await enqueue(page, [REPLACING])
    await expectPlanned(page, [REPLACING])
    const pane = await openDetail(page, REPLACING)
    await pane.getByTestId('show-changes').click()
    const toggle = pane.getByTestId('toggle-files')
    const rows = pane.getByTestId('tag-row')
    await expect(toggle).toHaveAccessibleName('Expand all')
    await expect(rows).toHaveCount(0)
    await toggle.click()
    await expect(toggle).toHaveAccessibleName('Collapse all')
    await expect(rows.first()).toBeVisible()
    await toggle.click()
    await expect(toggle).toHaveAccessibleName('Expand all')
    await expect(rows).toHaveCount(0)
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

test('a re-run of the match after a file is removed matches the files that are left', async ({
    page,
    server,
}) => {
    await page.goto(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    await enqueue(page, [READY])
    await expectPlanned(page, [READY])
    const pane = await openDetail(page, READY)
    const folder = await pane.getByTestId('detail-path').textContent()
    await rm(path.join(folder ?? '', '02.flac'))
    await pane.getByTestId('passed-checks').click()
    await pane.getByRole('button', { name: 'Re-run Metadata match' }).click()
    await expect(badge(page, READY)).toHaveText('failed', { timeout: PLANNING_MS })
    await expect(pane.getByTestId('missing-tracks').locator('li')).toHaveText([
        'disc 1, track 2: Part II',
    ])
})

test('Queue and re-run all checks queues a folder from its detail', async ({
    page,
    server,
}) => {
    await page.goto(server.url('/'))
    await row(page, WARNED).locator('button.link').click()
    const pane = page.getByRole('complementary', { name: 'Folder detail' })
    await pane.getByRole('button', { name: 'Queue and re-run all checks' }).click()
    await expectPlanned(page, [WARNED])
})
