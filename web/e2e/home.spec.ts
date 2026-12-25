import { badge, expectPlanned, row, SECTION } from './app.ts'
import { expect, test } from './fixtures.ts'
import {
    IMPORTABLE,
    NOT_IMPORTABLE,
    READY,
    SKIPPED,
    UNDECODABLE,
    UNIDENTIFIED,
    UNIDENTIFIED_ID,
} from './names.ts'

import type { Locator, Page } from '@playwright/test'

const REICH = IMPORTABLE.filter(name => name.startsWith('Steve Reich'))

function folderDetail(page: Page): Locator {
    return page.getByRole('complementary', { name: 'Folder detail' })
}

function checkbox(page: Page, name: string): Locator {
    return row(page, name).getByRole('checkbox')
}

test.beforeEach(async ({ page, server }) => {
    await page.goto(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
})

test('the table lists each importable folder as pending, in name order', async ({
    page,
}) => {
    const names = page.locator('table.ftable:not(.ftable-blocked) tbody .name')
    await expect(names).toHaveText(IMPORTABLE)
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText('pending')
    }
})

test('the filter narrows the rows by name, in any case', async ({ page }) => {
    await page.getByLabel('Filter').fill('REICH')
    await expect(page.locator('table.ftable tbody .name')).toHaveText(REICH)
})

test('the header checkbox selects only the filtered rows, then shows them as mixed', async ({
    page,
}) => {
    const header = page.getByRole('checkbox', { name: 'Select all matching rows' })
    await page.getByLabel('Filter').fill('reich')
    await header.click()
    await expect(header).toBeChecked()
    await page.getByLabel('Filter').fill('')
    for (const name of IMPORTABLE) {
        await expect(checkbox(page, name)).toBeChecked({ checked: REICH.includes(name) })
    }
    await expect(header).toHaveJSProperty('indeterminate', true)
    await header.click()
    for (const name of IMPORTABLE) {
        await expect(checkbox(page, name)).toBeChecked()
    }
    await header.click()
    for (const name of IMPORTABLE) {
        await expect(checkbox(page, name)).not.toBeChecked()
    }
})

test('a shift-click selects the range and Queue selected queues only those releases', async ({
    page,
}) => {
    const chosen = IMPORTABLE.slice(0, 4)
    await checkbox(page, IMPORTABLE[0] ?? '').click()
    await checkbox(page, IMPORTABLE[3] ?? '').click({ modifiers: ['Shift'] })
    for (const name of IMPORTABLE) {
        await expect(checkbox(page, name)).toBeChecked({ checked: chosen.includes(name) })
    }
    await page.getByTestId('import-selected').click()
    await expectPlanned(page, chosen)
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText(
            chosen.includes(name) ? SECTION : 'pending',
        )
    }
})

test('Queue all queues every importable release', async ({ page }) => {
    await page.getByTestId('import-all').click()
    await expectPlanned(page)
    await expect(page.getByTestId('import-all')).toBeDisabled()
})

test('a click on a name opens its folder detail, and Queue this folder queues it alone', async ({
    page,
}) => {
    await row(page, READY).locator('button.link').click()
    const pane = folderDetail(page)
    await expect(pane).toBeInViewport()
    await expect(pane.getByTestId('no-cached-plan')).toBeVisible()
    await expect(pane.getByTestId('files')).toContainText('Audio')
    await pane.getByTestId('import-folder').click()
    await expectPlanned(page, [READY])
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText(name === READY ? 'ready' : 'pending')
    }
})

test('a folder queued with a release ID is matched to that release', async ({ page }) => {
    await row(page, UNIDENTIFIED).locator('button.link').click()
    const pane = folderDetail(page)
    await pane.getByTestId('queue-by-id-answer').fill(UNIDENTIFIED_ID)
    await pane.getByTestId('queue-by-id-submit').click()
    await expect(badge(page, UNIDENTIFIED)).toHaveText('ready', { timeout: 60_000 })
})

test('a rejected and a skipped folder open their detail with their reason and files', async ({
    page,
}) => {
    await page.getByTestId('not-importable').click()
    for (const name of NOT_IMPORTABLE) {
        await row(page, name).locator('button.link').click()
        const pane = folderDetail(page)
        await expect(pane.locator('.detail-title .name')).toHaveText(name)
        await expect(pane.getByTestId('folder-reason')).toHaveText(/.+/)
        await expect(pane.getByTestId('files')).toBeVisible()
        await expect(pane.getByTestId('import-folder')).toBeDisabled()
    }
})

test('the Not importable group is collapsed and lists each refused folder with its reason', async ({
    page,
}) => {
    const group = page.getByTestId('not-importable')
    await expect(group).toHaveText(`Not importable (${String(NOT_IMPORTABLE.length)})`)
    await expect(group).toHaveAttribute('aria-expanded', 'false')
    await expect(page.locator('table.ftable-blocked')).toBeHidden()
    await group.click()
    for (const name of NOT_IMPORTABLE) {
        await expect(row(page, name)).toBeVisible()
        await expect(checkbox(page, name)).toBeDisabled()
        await expect(row(page, name).locator('.release-reason')).toHaveText(/.+/)
    }
})

test('a cut reason shows in full in a tooltip on hover and on focus', async ({
    page,
}) => {
    await page.getByTestId('not-importable').click()
    const reason = row(page, SKIPPED).locator('.release-reason .reason-text')
    const full = /^Its cache file .+ cannot be read; delete it to plan the release again$/
    await expect(reason).toHaveAttribute('tabindex', '0')
    await reason.hover()
    const tooltip = page.getByRole('tooltip')
    await expect(tooltip).toHaveText(full)
    await page.mouse.move(0, 0)
    await expect(tooltip).toBeHidden()
    await reason.focus()
    await expect(tooltip).toHaveText(full)
})

test('a name that is not UTF-8 shows its cp1252 reading, a badge, and its bytes', async ({
    page,
}) => {
    const undecodable = row(page, UNDECODABLE)
    await expect(undecodable.locator('.name')).toHaveText(UNDECODABLE)
    const encoding = undecodable.getByTestId('not-utf8')
    await encoding.hover()
    await expect(encoding).toHaveText('not UTF-8')
    await expect(encoding).toHaveAttribute(
        'title',
        String.raw`bytes: Caf\xe9 Tacvba - Re`,
    )
})

test('/ focuses the filter, and j, x, and Shift+X select rows from the keyboard', async ({
    page,
}) => {
    await page.keyboard.press('/')
    await expect(page.getByLabel('Filter')).toBeFocused()
    await page.getByLabel('Filter').blur()
    await page.keyboard.press('j')
    await page.keyboard.press('x')
    await page.keyboard.press('j')
    await page.keyboard.press('j')
    await page.keyboard.press('Shift+X')
    const chosen = IMPORTABLE.slice(0, 3)
    for (const name of IMPORTABLE) {
        await expect(checkbox(page, name)).toBeChecked({ checked: chosen.includes(name) })
    }
})

test('Shift+A selects the matching rows and i imports them', async ({ page }) => {
    const filter = page.getByLabel('Filter')
    await filter.fill('reich')
    await filter.blur()
    await page.keyboard.press('Shift+A')
    await filter.fill('')
    await filter.blur()
    await page.keyboard.press('i')
    await expectPlanned(page, REICH)
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText(
            REICH.includes(name) ? SECTION : 'pending',
        )
    }
})

test('Shift+I queues every importable release', async ({ page }) => {
    await page.keyboard.press('Shift+I')
    await expectPlanned(page)
})

test('a state shows what it means in a tooltip on hover and on focus', async ({
    page,
}) => {
    const state = badge(page, READY)
    await state.hover()
    const tooltip = page.getByRole('tooltip')
    await expect(tooltip).toContainText('A check of its cached plan has not run')
    await page.mouse.move(0, 0)
    await expect(tooltip).toBeHidden()
    await state.focus()
    await expect(tooltip).toContainText('A check of its cached plan has not run')
    await expect(state).toHaveAttribute('aria-describedby', /.+/)
})
