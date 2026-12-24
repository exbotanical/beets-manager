import { badge, badges, expectReview, openDetail, startAll } from './app.ts'
import { expect, test } from './fixtures.ts'
import { IMPORTABLE, READY } from './names.ts'

import type { Locator, Page } from '@playwright/test'

const SECTION = /^(failed|ready|unidentified)$/

async function animationOf(element: Locator): Promise<string> {
    return element.evaluate(node => getComputedStyle(node).animationName)
}

function lookingUp(page: Page): Locator {
    return badges(page, 'looking up')
}

// The meters of the rows whose state reads `label`.
function meters(page: Page, label: string, meter: string): Locator {
    return page
        .locator('table.ftable tr.frow')
        .filter({
            has: page.locator('.state-badge', { hasText: new RegExp(`^${label}$`) }),
        })
        .locator(meter)
}

test('each row shows its stage while the run plans', async ({ page, launchServer }) => {
    // One worker moves one file at a time, so one row is at each gate.
    const server = await launchServer(['resources.workers = 1'])
    await server.setGate('hashing', true)
    await startAll(page, server)
    const hashing = badges(page, 'hashing')
    await expect(hashing).toHaveCount(1)
    await expect(meters(page, 'hashing', 'progress.meter[value="0"]')).toHaveCount(1)
    await expect(badges(page, 'queued')).toHaveCount(IMPORTABLE.length - 1)
    await server.setGate('checking', true)
    await server.setGate('hashing', false)
    await expect(badges(page, 'checking')).toHaveCount(1)
    await server.setGate('scanning for malware', true)
    await server.setGate('checking', false)
    const scanning = badges(page, 'scanning for malware')
    await expect(scanning).toHaveCount(1)
    await expect(
        meters(page, 'scanning for malware', 'progress.meter[max="100"]'),
    ).toHaveCount(1)
    await server.setGate('looking up releases', true)
    await server.setGate('scanning for malware', false)
    await expect(lookingUp(page)).toHaveCount(1)
    await expect(meters(page, 'looking up', 'progress.meter:not([value])')).toHaveCount(1)
    await server.setGate('looking up releases', false)
    await expectReview(page)
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText(SECTION)
    }
})

test('a pending destination shows its template until the lookup resolves it', async ({
    page,
    server,
}) => {
    await server.setGate('looking up releases', true)
    await startAll(page, server)
    await expect(lookingUp(page)).toHaveCount(1)
    const ready = await openDetail(page, READY)
    const pending = ready.getByTestId('segment-pending')
    await expect(pending).toHaveText(['$albumartist', '$album%aunique{}'])
    for (const segment of await pending.all()) {
        await expect(segment).toHaveClass('pending')
        await expect(segment).toHaveAttribute('aria-busy', 'true')
    }
    await server.setGate('looking up releases', false)
    await expect(ready.getByTestId('segment')).toHaveText(['Steve Reich', 'Drumming'])
    await expect(pending).toHaveCount(0)
})

test('reduced motion stops the shimmer and the meter animation', async ({
    page,
    server,
}) => {
    await server.setGate('looking up releases', true)
    await startAll(page, server)
    await expect(lookingUp(page)).toHaveCount(1)
    const shimmer = (await openDetail(page, READY)).getByTestId('segment-pending').first()
    const meter = page.locator('table.ftable progress.meter:not([value])').first()
    expect(await animationOf(shimmer)).not.toBe('none')
    expect(await animationOf(meter)).not.toBe('none')
    await page.emulateMedia({ reducedMotion: 'reduce' })
    expect(await animationOf(shimmer)).toBe('none')
    expect(await animationOf(meter)).toBe('none')
})

test('Stop drains the run and the button then reads Abort', async ({ page, server }) => {
    await server.setGate('looking up releases', true)
    await startAll(page, server)
    await expect(lookingUp(page)).toHaveCount(1)
    const stop = page.getByTestId('stop')
    const controls = page.getByTestId('run-controls')
    await stop.click()
    await expect(stop).toHaveText('Abort')
    await expect(page.locator('pre.log')).toContainText('press Stop again to abort')
    await expect(controls).toContainText('planning')
    await server.setGate('looking up releases', false)
    await expect(controls).toContainText('The run is finished.')
    await expect(page.getByRole('link', { name: 'Review' })).toHaveCount(0)
})

test('Abort ends a run that is still looking up', async ({ page, server }) => {
    await server.setGate('looking up releases', true)
    await startAll(page, server)
    await expect(lookingUp(page)).toHaveCount(1)
    const stop = page.getByTestId('stop')
    await stop.click()
    await expect(stop).toHaveText('Abort')
    await stop.click()
    await expect(page.getByTestId('run-controls')).toContainText('The run is finished.')
})
