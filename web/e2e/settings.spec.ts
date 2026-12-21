import { readFile } from 'node:fs/promises'

import { expect, test } from './fixtures.ts'

import type { Page } from '@playwright/test'

function trigger(page: Page, name: string) {
    return page.getByRole('button', { name, exact: true })
}

test.beforeEach(async ({ page, server }) => {
    await page.goto(server.url('/settings'))
    await expect(page.locator('[id="web.theme"]')).toBeVisible()
})

test('a collapsed section stays collapsed after a reload', async ({ page }) => {
    const theme = page.locator('[id="web.theme"]')
    const replaced = page.locator('[id="paths.replaced"]')
    await trigger(page, 'Web app [web]').click()
    await expect(theme).toBeHidden()
    await page.reload()
    await expect(replaced).toBeVisible()
    await expect(theme).toBeHidden()
    await trigger(page, 'Web app [web]').click()
    await expect(theme).toBeVisible()
    await page.reload()
    await expect(theme).toBeVisible()
})

test('Collapse all and Expand all set every section, and a reload keeps it', async ({
    page,
}) => {
    const fields = page.locator('[id="web.theme"], [id="paths.replaced"]')
    await page.getByTestId('collapse-all').click()
    await expect(page.locator('.setting')).toHaveCount(0)
    await page.reload()
    await expect(trigger(page, 'Paths [paths]')).toHaveAttribute('aria-expanded', 'false')
    await expect(page.locator('.setting')).toHaveCount(0)
    await page.getByTestId('expand-all').click()
    await expect(fields).toHaveCount(2)
    await expect(trigger(page, 'Device [share.targets.soulseek.device]')).toHaveAttribute(
        'aria-expanded',
        'true',
    )
})

test('the save bar counts an edit and its section shows it unsaved', async ({ page }) => {
    await page.locator('[id="web.theme"]').selectOption('liner_notes')
    await expect(page.getByTestId('savebar')).toContainText('1 unsaved change')
    await expect(page.getByTestId('section-web').locator('.count-tag')).toContainText([
        '1 unsaved',
    ])
    await page.getByRole('button', { name: 'Discard', exact: true }).click()
    await expect(page.getByTestId('savebar')).toContainText('No unsaved changes')
})

// The ID and the input value of each setting row of the page.
async function rows(page: Page): Promise<string[]> {
    return page
        .locator('.setting')
        .evaluateAll(settings =>
            settings.map(
                setting =>
                    `${setting.dataset.test ?? ''}=${setting.querySelector('input')?.value ?? ''}`,
            ),
        )
}

const DEVICE = {
    model: 'FiiO_M21',
    path: '/sdcard/Music',
    syncthing_folder: 'music',
    syncthing_device: 'DEVICE-ID',
    syncthing_package: 'com.github.catfriend1.syncthingandroid',
    syncthing_config: '/home/u/.local/state/syncthing/config.xml',
}

async function addDevice(page: Page): Promise<void> {
    await page.getByRole('button', { name: 'Add device', exact: true }).click()
    for (const [key, value] of Object.entries(DEVICE)) {
        await page.locator(`[id="share.targets.soulseek.device.${key}"]`).fill(value)
        await page.locator(`[id="share.targets.soulseek.device.${key}"]`).blur()
    }
}

async function save(page: Page): Promise<void> {
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByText('Saved.', { exact: true })).toBeVisible()
}

test('Discard restores the loaded settings after an added device and target', async ({
    page,
}) => {
    const before = await rows(page)
    await addDevice(page)
    await page.getByLabel('New key of Share targets').fill('m21')
    await page
        .getByTestId('section-share.targets')
        .getByRole('button', { name: 'Add', exact: true })
        .click()
    await expect(page.locator('[id="share.targets.m21.root"]')).toBeVisible()
    await page.getByRole('button', { name: 'Discard', exact: true }).click()
    await expect(page.getByTestId('savebar')).toContainText('No unsaved changes')
    await expect(page.locator('[id="share.targets.m21.root"]')).toHaveCount(0)
    expect(await rows(page)).toEqual(before)
})

test('a save drops an added target without values and keeps the saved edit', async ({
    page,
    server,
}) => {
    await page.getByLabel('New key of Share targets').fill('m21')
    await page
        .getByTestId('section-share.targets')
        .getByRole('button', { name: 'Add', exact: true })
        .click()
    await expect(page.locator('[id="share.targets.m21.root"]')).toBeVisible()
    await page.locator('[id="web.theme"]').selectOption('liner_notes')
    await save(page)
    await expect(page.locator('[id="share.targets.m21.root"]')).toHaveCount(0)
    await expect(page.locator('[id="web.theme"]')).toHaveValue('liner_notes')
    expect(await readFile(server.configFile, 'utf8')).toMatch(
        /^\s*theme = "liner_notes"$/m,
    )
})

test('an added device is saved to config.toml, and Remove and Save remove it', async ({
    page,
    server,
}) => {
    await addDevice(page)
    await save(page)
    const added = await readFile(server.configFile, 'utf8')
    await page.getByRole('button', { name: 'Remove device', exact: true }).click()
    await save(page)
    const removed = await readFile(server.configFile, 'utf8')
    expect([added, removed]).toEqual([
        expect.stringMatching(/model = "FiiO_M21"/),
        expect.not.stringMatching(/FiiO_M21/),
    ])
})

test('every option of every enum setting shows a label in place of its value', async ({
    page,
}) => {
    const schema: unknown = await page.evaluate(async () => {
        const response = await fetch('/api/settings')
        const body: unknown = await response.json()
        return typeof body === 'object' && body !== null && 'schema' in body
            ? body.schema
            : null
    })
    await page.getByTestId('expand-all').click()
    const options = await page
        .locator('.setting select option')
        .evaluateAll(elements =>
            elements.map(element => [
                element.getAttribute('value') ?? '',
                element.textContent?.trim() ?? '',
            ]),
        )
    const shown = new Set(options.map(([value]) => value))
    expect([
        enumValues(schema).filter(value => !shown.has(value)),
        options.filter(([value, label]) => label === '' || label === value),
    ]).toEqual([[], []])
})

// Returns every value of every enum in a JSON schema.
function enumValues(schema: unknown): string[] {
    if (Array.isArray(schema)) {
        return schema.flatMap(item => enumValues(item))
    }
    if (typeof schema !== 'object' || schema === null) {
        return []
    }
    return Object.entries(schema).flatMap(([key, value]) =>
        key === 'enum' && Array.isArray(value) ? value.map(String) : enumValues(value),
    )
}

test('a refused save shows each error at its field and its section, and writes nothing', async ({
    page,
    server,
}) => {
    const before = await readFile(server.configFile, 'utf8')
    const limit = page.locator('[id="lookup.musicbrainz_search_limit"]')
    await limit.fill('0')
    await limit.blur()
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByTestId('savebar').getByRole('alert')).toContainText(
        'lookup.musicbrainz_search_limit',
    )
    await expect(limit).toHaveAttribute('aria-invalid', 'true')
    await expect(
        page
            .getByTestId('setting-lookup.musicbrainz_search_limit')
            .locator('.setting-errors'),
    ).toBeVisible()
    await expect(
        page.getByTestId('section-lookup').getByTestId('section-errors'),
    ).toHaveText('1 error')
    expect(await readFile(server.configFile, 'utf8')).toBe(before)
})
