import { detail, expectPlanned, openDetail, reviewAll, row } from './app.ts'
import { expect, test } from './fixtures.ts'
import { IMPORTABLE, READY } from './names.ts'

import type { Page } from '@playwright/test'

// The browser logs each error status, such as the 404 of a release without a cover
// and of the run before one starts, which the page expects.
const FAILED_LOAD = 'Failed to load resource:'

/** Collects the page's console errors, other than error statuses, and its exceptions. */
function watchErrors(page: Page): string[] {
    const errors: string[] = []
    page.on('console', message => {
        if (message.type() === 'error' && !message.text().startsWith(FAILED_LOAD)) {
            errors.push(message.text())
        }
    })
    page.on('pageerror', error => errors.push(error.message))
    return errors
}

function nav(page: Page, name: string) {
    return page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name })
}

function title(page: Page) {
    return detail(page).locator('.detail-title .name')
}

test('the nav links switch the view and the URL, and back and forward follow them', async ({
    page,
    server,
}) => {
    const errors = watchErrors(page)
    await page.goto(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    await nav(page, 'Settings').click()
    await expect(page).toHaveURL(server.url('/settings'))
    await expect(page.locator('[id="web.theme"]')).toBeVisible()
    await expect(page.locator('table.ftable')).toHaveCount(0)
    await nav(page, 'Downloads').click()
    await expect(page).toHaveURL(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    await page.goBack()
    await expect(page.locator('[id="web.theme"]')).toBeVisible()
    await page.goForward()
    await expect(row(page, READY)).toBeVisible()
    await nav(page, 'Settings').click()
    await page.getByRole('link', { name: 'beets-manager' }).click()
    await expect(page).toHaveURL(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    expect(errors).toEqual([])
})

test('once planned, a click on each name opens its detail, and the views switch', async ({
    page,
    server,
}) => {
    const errors = watchErrors(page)
    await reviewAll(page, server)
    for (const name of IMPORTABLE) {
        await openDetail(page, name)
        await expect(title(page)).toHaveText(name)
    }
    await nav(page, 'Settings').click()
    await expect(page.locator('[id="web.theme"]')).toBeVisible()
    await nav(page, 'Downloads').click()
    await expectPlanned(page)
    await openDetail(page, READY)
    await expect(title(page)).toHaveText(READY)
    await row(page, READY).getByRole('checkbox').check()
    await page.getByTestId('review-selected').click()
    await expect(page).toHaveURL(/\/review\?jobs=[0-9a-f]{32}$/)
    await expect(page.getByRole('heading', { name: 'Review', exact: true })).toBeVisible()
    await page.goBack()
    await expect(row(page, READY)).toBeVisible()
    expect(errors).toEqual([])
})

test('the detail buttons step to the next and previous release and close it', async ({
    page,
    server,
}) => {
    await reviewAll(page, server)
    const index = IMPORTABLE.indexOf(READY)
    const pane = await openDetail(page, READY)
    await pane.getByTestId('next').click()
    await expect(title(page)).toHaveText(IMPORTABLE[index + 1] ?? '')
    await pane.getByTestId('previous').click()
    await expect(title(page)).toHaveText(READY)
    await pane.getByTestId('close').click()
    await expect(pane).toBeHidden()
})

test('a row checkbox selects the row for the bulk bar', async ({ page, server }) => {
    await reviewAll(page, server)
    const bulk = page.getByTestId('bulk-actions')
    await row(page, READY).getByRole('checkbox').check()
    await expect(bulk).toContainText('1 selected')
    await row(page, READY).getByRole('checkbox').uncheck()
    await expect(bulk).toBeHidden()
})
