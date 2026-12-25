import { badge, badges, expectPlanned, openDetail, SECTION, startAll } from './app.ts'
import { expect, test } from './fixtures.ts'
import { IMPORTABLE, INFECTED, LONG, READY } from './names.ts'

import type { Locator, Page } from '@playwright/test'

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

test('each row shows its stage while its job plans', async ({ page, launchServer }) => {
    // One worker plans one job at a time, so one row is at each gate.
    const server = await launchServer(['resources.workers = 1'])
    await server.setGate('hashing', true)
    await startAll(page, server)
    const hashing = badges(page, 'hashing')
    await expect(hashing).toHaveCount(1)
    await expect(meters(page, 'hashing', 'progress.meter[value="0"]')).toHaveCount(1)
    await expect(badges(page, 'queued')).toHaveCount(IMPORTABLE.length - 1)
    await expect(page.locator('[data-test^=place-]')).toHaveText(
        Array.from(
            { length: IMPORTABLE.length - 1 },
            (_, index) => `#${String(index + 1)}`,
        ),
        { useInnerText: true },
    )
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
    await expectPlanned(page)
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText(SECTION)
    }
})

test('a pending destination shows its template until the lookup resolves it', async ({
    page,
    launchServer,
}) => {
    const server = await launchServer(['resources.workers = 1'])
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
    launchServer,
}) => {
    const server = await launchServer(['resources.workers = 1'])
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

test('a job whose checks end waits for the lookup lane as looking up, never as a finished stage', async ({
    page,
    launchServer,
}) => {
    // Every job plans at once; the lookups run one at a time.
    const server = await launchServer([
        `resources.workers = ${String(IMPORTABLE.length)}`,
    ])
    await server.setGate('looking up releases', true)
    await startAll(page, server)
    // The infected release fails its malware check, and the long one its content check;
    // each check blocks the lookup.
    const blocked = [INFECTED, LONG]
    const lookups = IMPORTABLE.filter(name => !blocked.includes(name))
    for (const name of lookups) {
        await expect(badge(page, name)).toHaveText('looking up')
    }
    for (const name of blocked) {
        await expect(badge(page, name)).toHaveText('failed')
    }
    for (const finished of ['hashing', 'checking', 'scanning for malware', 'queued']) {
        await expect(badges(page, finished)).toHaveCount(0)
    }
    await server.setGate('looking up releases', false)
    await expectPlanned(page)
})
