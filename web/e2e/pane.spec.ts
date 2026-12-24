import AxeBuilder from '@axe-core/playwright'

import { reviewAll, row } from './app.ts'
import { expect, test } from './fixtures.ts'
import { IMPORTABLE, READY } from './names.ts'

const WCAG_A_AA = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']

// Below 1100 px the pane is a sheet over the table; above, it is beside the table.
const VIEWPORTS = [
    { name: 'narrow', width: 900, height: 800 },
    { name: 'wide', width: 1400, height: 900 },
]

for (const viewport of VIEWPORTS) {
    test.describe(`at a ${viewport.name} viewport`, () => {
        test.use({ viewport: { width: viewport.width, height: viewport.height } })

        test('a click on a name shows the detail in view with the focus, and Esc returns it', async ({
            page,
            server,
        }) => {
            await reviewAll(page, server)
            const name = row(page, READY).locator('button.link')
            await name.click()
            const pane = page.locator('.detail-pane')
            const title = pane.locator('.detail-title .name')
            await expect(pane).toBeInViewport()
            await expect(page.locator('#detail-title')).toBeFocused()
            await expect(row(page, READY)).toHaveAttribute('data-opened', 'true')
            const index = IMPORTABLE.indexOf(READY)
            await page.keyboard.press('j')
            await expect(title).toHaveText(IMPORTABLE[index + 1] ?? '')
            await page.keyboard.press('k')
            await expect(title).toHaveText(READY)
            await page.keyboard.press('Escape')
            await expect(pane).toBeHidden()
            await expect(name).toBeFocused()
        })

        test('the detail and the bulk editor meet WCAG A and AA', async ({
            page,
            server,
        }) => {
            await reviewAll(page, server)
            await row(page, READY).locator('button.link').click()
            const pane = page.locator('.detail-pane')
            await expect(pane).toBeInViewport()
            // The pane fades in; its colours are its own once it is opaque.
            await expect(pane).toHaveCSS('opacity', '1')
            const detail = await new AxeBuilder({ page }).withTags(WCAG_A_AA).analyze()
            await page.keyboard.press('Escape')
            await row(page, READY).getByRole('checkbox').check()
            await row(page, IMPORTABLE[0] ?? '')
                .getByRole('checkbox')
                .check()
            await expect(page.getByTestId('bulk-editor')).toBeInViewport()
            await expect(pane).toHaveCSS('opacity', '1')
            const editor = await new AxeBuilder({ page }).withTags(WCAG_A_AA).analyze()
            expect(
                [...detail.violations, ...editor.violations].map(
                    violation => violation.id,
                ),
            ).toEqual([])
        })
    })
}
