import { openDetail, openTooltip, reviewAll, row, watchViolations } from './app.ts'
import { expect, test } from './fixtures.ts'
import { READY, UNDECODABLE } from './names.ts'

const THEMES = ['studio', 'liner_notes', 'instrument_panel']
const APPEARANCES = ['light', 'dark']

for (const theme of THEMES) {
    for (const appearance of APPEARANCES) {
        test(`no page of ${theme} ${appearance} violates the content security policy`, async ({
            page,
            launchServer,
        }) => {
            const server = await launchServer([
                `web.theme = "${theme}"`,
                `web.appearance = "${appearance}"`,
            ])
            const violations = await watchViolations(page)
            await page.goto(server.url('/'))
            await row(page, READY).locator('button.link').click()
            await expect(
                page
                    .getByRole('complementary', { name: 'Folder detail' })
                    .getByTestId('files'),
            ).toBeVisible()
            await violations.checkpoint()
            await reviewAll(page, server)
            const html = page.locator('html')
            await expect(html).toHaveAttribute('data-theme', theme)
            await expect(html).toHaveAttribute('data-appearance', appearance)
            await violations.checkpoint()

            const pane = await openDetail(page, UNDECODABLE)
            await pane.getByTestId('show-changes').click()
            await pane.getByTestId('toggle-files').click()
            await pane.getByTestId('tag-view-raw').click()
            await openTooltip(page)
            await violations.checkpoint()

            const options = page.locator('.listbox .option')
            await pane.getByLabel('Genres').click()
            await page.keyboard.type('K')
            await expect(options.first()).toBeVisible()
            await page.keyboard.press('Escape')
            await pane.getByLabel('Category').click()
            await page.keyboard.type('J')
            await expect(options.first()).toBeVisible()
            await violations.checkpoint()

            await page.keyboard.press('Escape')
            await row(page, UNDECODABLE).getByRole('checkbox').check()
            await row(page, READY).getByRole('checkbox').check()
            await expect(page.getByTestId('bulk-editor')).toBeVisible()
            await page.getByTestId('bulk-selection').click()
            await violations.checkpoint()

            await page.goto(server.url('/review'))
            await expect(
                page.getByRole('heading', { name: 'Review', exact: true }),
            ).toBeVisible()
            await violations.checkpoint()
            await page.goto(server.url('/settings'))
            await page.getByTestId('expand-all').click()
            await expect(page.locator('[id="web.theme"]')).toBeVisible()
            await violations.checkpoint()

            expect(violations.unprotected).toEqual([])
        })
    }
}
