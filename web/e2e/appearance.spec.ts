import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'

import { expect, test } from './fixtures.ts'

import type { E2eServer } from './server.ts'
import type { Page } from '@playwright/test'

type Scheme = 'dark' | 'light'

interface Resolution {
    mode: 'dark' | 'light' | 'system'
    system: Scheme
    scheme: Scheme
}

const RESOLVED = [
    { mode: 'light', system: 'dark', scheme: 'light' },
    { mode: 'dark', system: 'light', scheme: 'dark' },
    { mode: 'system', system: 'dark', scheme: 'dark' },
    { mode: 'system', system: 'light', scheme: 'light' },
] satisfies readonly Resolution[]

const REQUIRED = [
    'bg',
    'surface',
    'surface_2',
    'surface_3',
    'line',
    'line_strong',
    'text',
    'text_2',
    'text_3',
    'accent',
    'accent_text',
    'accent_ink',
    'accent_weak',
    'ok',
    'ok_weak',
    'warn',
    'warn_weak',
    'danger',
    'danger_weak',
    'focus',
    'shadow',
    'control_line',
]

async function expectScheme(page: Page, scheme: Scheme): Promise<void> {
    await expect(page.locator('html')).toHaveAttribute('data-appearance', scheme)
}

// Counts the page's loads, so that a test can show that a change needs no reload.
function countLoads(page: Page): () => number {
    let loads = 0
    page.on('load', () => {
        loads += 1
    })
    return () => loads
}

/** Returns a theme file of one dark appearance whose background is `bg`. */
function darkTheme(name: string, bg: string): string {
    const colours = REQUIRED.map(key => `${key} = "${key === 'bg' ? bg : '#d8dee9'}"`)
    return [`name = "${name}"`, '', '[dark]', ...colours, ''].join('\n')
}

/** Starts a server whose themes folder is a new directory; returns both. */
async function themedServer(
    launchServer: (config?: readonly string[]) => Promise<E2eServer>,
): Promise<{ server: E2eServer; themes: string }> {
    const themes = await mkdtemp(path.join(tmpdir(), 'beets-manager-themes-'))
    const server = await launchServer([`appearance.themes_dir = "${themes}"`])
    return { server, themes }
}

for (const { mode, system, scheme } of RESOLVED) {
    test(`the mode ${mode} selected in Settings with a ${system} system shows ${scheme}`, async ({
        page,
        server,
    }) => {
        const loads = countLoads(page)
        await page.emulateMedia({ colorScheme: system })
        await page.goto(server.url('/settings'))
        const selected = page.locator('#selection-mode')
        await expect(selected).toBeEnabled()
        await selected.selectOption(mode)
        await expectScheme(page, scheme)
        expect(loads()).toBe(1)
        await page.reload()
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

test('a theme selected in Settings applies at once, and a change of its file reaches the open page', async ({
    page,
    launchServer,
}) => {
    const { server, themes } = await themedServer(launchServer)
    const file = path.join(themes, 'nord.toml')
    await writeFile(file, darkTheme('Nord', '#2e3440'))
    const loads = countLoads(page)
    await page.emulateMedia({ colorScheme: 'light' })
    await page.goto(server.url('/settings'))
    await page.locator('#selection-theme').selectOption('nord')
    const body = page.locator('body')
    await expect(body).toHaveCSS('background-color', 'rgb(46, 52, 64)')
    await writeFile(file, darkTheme('Nord', '#3b4252'))
    await page.evaluate(() => globalThis.dispatchEvent(new Event('focus')))
    await expect(body).toHaveCSS('background-color', 'rgb(59, 66, 82)')
    expect(loads()).toBe(1)
    await rm(themes, { recursive: true })
})

test('an invalid theme is listed disabled with its reason', async ({
    page,
    launchServer,
}) => {
    const { server, themes } = await themedServer(launchServer)
    await writeFile(path.join(themes, 'broken.toml'), 'name = "Broken"\n')
    await page.goto(server.url('/settings'))
    const option = page.locator('#selection-theme option[value="broken"]')
    await expect(option).toBeDisabled()
    await expect(option).toContainText('invalid: neither [light] nor [dark] is present')
    await rm(themes, { recursive: true })
})
