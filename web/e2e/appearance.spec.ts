import { readFile } from 'node:fs/promises'

import { row } from './app.ts'
import { expect, test } from './fixtures.ts'
import { READY } from './names.ts'

import type { Page, Request } from '@playwright/test'

type Scheme = 'dark' | 'light'

interface Resolution {
    appearance: 'dark' | 'light' | 'system_default'
    system: Scheme
    scheme: Scheme
}

const RESOLVED = [
    { appearance: 'light', system: 'dark', scheme: 'light' },
    { appearance: 'dark', system: 'light', scheme: 'dark' },
    { appearance: 'system_default', system: 'dark', scheme: 'dark' },
    { appearance: 'system_default', system: 'light', scheme: 'light' },
] satisfies readonly Resolution[]

const STORED = 'beets-manager.appearance'

async function expectScheme(page: Page, scheme: Scheme): Promise<void> {
    await expect(page.locator('html')).toHaveAttribute('data-appearance', scheme)
}

async function stored(page: Page): Promise<null | string> {
    return page.evaluate(key => localStorage.getItem(key), STORED)
}

// Counts the page's loads, so that a test can show that a change needs no reload.
function countLoads(page: Page): () => number {
    let loads = 0
    page.on('load', () => {
        loads += 1
    })
    return () => loads
}

for (const { appearance, system, scheme } of RESOLVED) {
    test(`web.appearance ${appearance} with a ${system} system shows ${scheme}`, async ({
        page,
        launchServer,
    }) => {
        const server = await launchServer([
            'web.theme = "instrument_panel"',
            `web.appearance = "${appearance}"`,
        ])
        await page.emulateMedia({ colorScheme: system })
        await page.goto(server.url('/'))
        await expect(page.locator('html')).toHaveAttribute(
            'data-theme',
            'instrument_panel',
        )
        await expectScheme(page, scheme)
    })
}

test('the system appearance switches the page without a reload', async ({
    page,
    server,
}) => {
    const loads = countLoads(page)
    await page.emulateMedia({ colorScheme: 'dark' })
    await page.goto(server.url('/'))
    await expectScheme(page, 'dark')
    await page.emulateMedia({ colorScheme: 'light' })
    await expectScheme(page, 'light')
    expect(loads()).toBe(1)
})

test('the toggle and Shift+D switch the appearance in this browser only', async ({
    page,
    server,
}) => {
    const before = await readFile(server.configFile, 'utf8')
    await page.emulateMedia({ colorScheme: 'light' })
    await page.goto(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    await expectScheme(page, 'light')
    const requests: string[] = []
    const record = (request: Request): void => {
        requests.push(request.url())
    }
    page.on('request', record)
    await page.getByTestId('appearance-toggle').click()
    await expectScheme(page, 'dark')
    page.off('request', record)
    expect(await stored(page)).toBe('dark')
    expect(requests).toEqual([])
    await page.reload()
    await expectScheme(page, 'dark')
    await page.keyboard.press('Shift+D')
    await expectScheme(page, 'light')
    expect(await stored(page)).toBe('light')
    const filter = page.getByLabel('Filter')
    await filter.focus()
    await page.keyboard.press('Shift+D')
    await expect(filter).toHaveValue('D')
    await expectScheme(page, 'light')
    expect(await readFile(server.configFile, 'utf8')).toBe(before)
})

test('a theme saved in Settings applies at once', async ({ page, server }) => {
    const loads = countLoads(page)
    await page.goto(server.url('/settings'))
    await page.locator('[id="web.theme"]').selectOption('liner_notes')
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByText('Saved.', { exact: true })).toBeVisible()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'liner_notes')
    expect(loads()).toBe(1)
    expect(await readFile(server.configFile, 'utf8')).toMatch(
        /^\s*theme = "liner_notes"$/m,
    )
})
