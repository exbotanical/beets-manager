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

test('the table lists each importable folder as not checked, in name order', async ({
    page,
}) => {
    const names = page.locator('table.ftable:not(.ftable-blocked) tbody .name')
    await expect(names).toHaveText(IMPORTABLE)
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText('not checked')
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
    await expect(header).toHaveAttribute('aria-checked', 'mixed')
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
            chosen.includes(name) ? SECTION : 'not checked',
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
        await expect(badge(page, name)).toHaveText(
            name === READY ? 'ready' : 'not checked',
        )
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
            REICH.includes(name) ? SECTION : 'not checked',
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

// The filter and the toolbar's groups are on one line when they overlap vertically.
async function oneLine(page: Page): Promise<boolean> {
    const boxes = await page
        .locator('.toolbar > .filter, .toolbar-group')
        .evaluateAll(elements => elements.map(element => element.getBoundingClientRect()))
    const lowestTop = Math.max(...boxes.map(box => box.top))
    const highestBottom = Math.min(...boxes.map(box => box.bottom))
    return lowestTop < highestBottom
}

for (const width of [1280, 1440]) {
    test(`the toolbar stays on one line at ${String(width)} px, with the detail closed and open`, async ({
        page,
    }) => {
        await page.setViewportSize({ width, height: 900 })
        const closed = await oneLine(page)
        await row(page, READY).locator('button.link').click()
        await expect(folderDetail(page)).toBeVisible()
        expect([closed, await oneLine(page)]).toEqual([true, true])
    })
}

test('each icon button of the toolbar is a target of at least 24 by 24 px', async ({
    page,
}) => {
    for (const box of await page
        .locator('.toolbar .btn-icon')
        .evaluateAll(elements =>
            elements.map(element => element.getBoundingClientRect()),
        )) {
        expect([box.width >= 24, box.height >= 24]).toEqual([true, true])
    }
})

test("a reload shows a placeholder, not the folder's state, until the queue gives the job's", async ({
    page,
}) => {
    await checkbox(page, READY).check()
    await page.getByTestId('import-selected').click()
    await expectPlanned(page, [READY])
    const gate: { open?: () => void } = {}
    const held = new Promise<void>(done => {
        gate.open = done
    })
    await page.route('**/api/queue', async route => {
        await held
        await route.continue()
    })
    await page.reload()
    const state = row(page, READY).locator('[data-test^=state-]')
    await expect(state).toHaveAttribute('role', 'status')
    await expect(state).toHaveText('')
    gate.open?.()
    await expect(badge(page, READY)).toHaveText('ready')
})
