import { reviewAll, row } from './app.ts'
import { expect, test } from './fixtures.ts'
import { INFECTED, LONG, READY } from './names.ts'

import type { Locator } from '@playwright/test'

// Above 1100 px the detail is a pane beside the table; at 1100 px, a sheet over it.
const VIEWPORTS = [
    { name: 'wide', width: 1440, height: 900 },
    { name: 'narrow', width: 1100, height: 900 },
]

async function height(locator: Locator): Promise<number> {
    const box = await locator.boundingBox()
    if (box === null) {
        throw new Error('the element has no box')
    }
    return Math.round(box.height)
}

/** Returns the lines that the element's text takes, by its line height. */
async function lines(locator: Locator): Promise<number> {
    return locator.evaluate(element => {
        const lineHeight = Number.parseFloat(getComputedStyle(element).lineHeight)
        return Math.round(element.getBoundingClientRect().height / lineHeight)
    })
}

for (const viewport of VIEWPORTS) {
    test.describe(`at a ${viewport.name} viewport`, () => {
        test.use({ viewport: { width: viewport.width, height: viewport.height } })

        test('a long name takes one line, a long reason two, and no button wraps', async ({
            page,
            server,
        }) => {
            await reviewAll(page, server)
            const long = row(page, LONG)
            await expect(long.locator('.reason-line')).toHaveCount(2)
            await expect(long.getByTestId('reason-more')).toHaveText('+4 more')
            expect(await height(long.locator('.name'))).toBe(
                await height(row(page, READY).locator('.name')),
            )
            expect(await height(long)).toBe(await height(row(page, INFECTED)))
            const buttons = page.locator('.toolbar-actions .btn')
            const heights = await Promise.all(
                (await buttons.all()).map(async button => height(button)),
            )
            expect(new Set(heights).size).toBe(1)
        })

        test("a detail's path wraps, and a long check error takes two lines", async ({
            page,
            server,
        }) => {
            await reviewAll(page, server)
            await row(page, LONG).locator('button.link').click()
            const pane = page.locator('.detail-pane')
            const path = pane.getByTestId('detail-path')
            await expect(path).toContainText(LONG)
            expect(
                await path.evaluate(
                    element => element.scrollWidth <= element.clientWidth,
                ),
            ).toBe(true)
            const content = pane.locator('li.check[data-check="content"]')
            expect(
                await lines(content.getByTestId('check-detail').locator('.clamp')),
            ).toBe(2)
        })
    })
}
