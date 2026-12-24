import AxeBuilder from '@axe-core/playwright'

import { openDetail, openTooltip, reviewAll, row } from './app.ts'
import { expect, test } from './fixtures.ts'
import { READY, REPLACING } from './names.ts'

import type { Page } from '@playwright/test'

const THEMES = ['studio', 'liner_notes', 'instrument_panel']
const APPEARANCES = ['light', 'dark']
// The tags of the WCAG 2.0 and 2.1 A and AA rules.
const WCAG_A_AA = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']

async function violations(page: Page): Promise<string[]> {
    const results = await new AxeBuilder({ page }).withTags(WCAG_A_AA).analyze()
    return results.violations.map(
        violation => `${violation.id} (${String(violation.nodes.length)})`,
    )
}

for (const theme of THEMES) {
    for (const appearance of APPEARANCES) {
        test(`the main views of ${theme} ${appearance} meet WCAG A and AA`, async ({
            page,
            launchServer,
        }) => {
            const server = await launchServer([
                `web.theme = "${theme}"`,
                `web.appearance = "${appearance}"`,
            ])
            await page.goto(server.url('/'))
            await expect(row(page, READY)).toBeVisible()
            expect(await violations(page)).toEqual([])

            await row(page, READY).locator('button.link').click()
            const folder = page.getByRole('complementary', { name: 'Folder detail' })
            await expect(folder.getByTestId('files')).toBeVisible()
            // The pane fades in; its colours are its own once it is opaque.
            await expect(folder).toHaveCSS('opacity', '1')
            expect(await violations(page)).toEqual([])
            await page.keyboard.press('Escape')

            await reviewAll(page, server)
            const pane = await openDetail(page, REPLACING)
            await pane.getByTestId('show-changes').click()
            await pane.getByTestId('toggle-files').click()
            await expect(pane.getByTestId('tag-row').first()).toBeVisible()
            await pane.getByTestId('passed-checks').click()
            await openTooltip(page)
            expect(await violations(page)).toEqual([])

            await page.goto(server.url('/review'))
            await expect(
                page.getByRole('heading', { name: 'Review', exact: true }),
            ).toBeVisible()
            expect(await violations(page)).toEqual([])

            await page.goto(server.url('/settings'))
            await page.getByTestId('expand-all').click()
            await expect(page.locator('[id="web.theme"]')).toBeVisible()
            expect(await violations(page)).toEqual([])
        })
    }
}
