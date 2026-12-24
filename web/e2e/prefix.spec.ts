import { expectPlanned, nav, row } from './app.ts'
import { expect, PREFIX, PROXIED_ORIGIN, test } from './fixtures.ts'
import { READY } from './names.ts'

function url(route: string): string {
    return `${PROXIED_ORIGIN}${PREFIX}${route}`
}

test('below a path prefix, the views, their links, the API, and the event stream load', async ({
    proxiedPage: page,
}) => {
    const events = page.waitForResponse(url('/api/queue/events'))
    await page.goto(url('/'))
    await expect(row(page, READY)).toBeVisible()
    expect((await events).status()).toBe(200)
    await nav(page, 'Settings').click()
    await expect(page).toHaveURL(url('/settings'))
    await expect(page.locator('[id="web.theme"]')).toBeVisible()
    await nav(page, 'Downloads').click()
    await expect(page).toHaveURL(url('/'))
    await page.getByTestId('import-all').click()
    await expectPlanned(page)
    await page.goto(url('/settings'))
    await expect(page.locator('[id="web.theme"]')).toBeVisible()
})
