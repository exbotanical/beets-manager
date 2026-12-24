import { expect } from '@playwright/test'

import { IMPORTABLE, READY, WARNED } from './names.ts'

import type { E2eServer } from './server.ts'
import type { Locator, Page } from '@playwright/test'

const CSP_PREFIX = 'CSP:'
// How long the jobs may plan: every worker's server plans its releases at once.
export const PLANNING_MS = 30_000
// The states of a job in review.
export const SECTION = /^(failed|ready|unidentified)$/
const SENTINEL = 'sentinel'

/** The content security policy violations of a page, and its responses without one. */
export interface Violations {
    // The URLs of the responses that had no content-security-policy header.
    readonly unprotected: string[]
    // Waits until every violation so far is reported, and fails unless none was.
    checkpoint: () => Promise<void>
}

export function row(page: Page, name: string): Locator {
    return page
        .locator('table.ftable tr.frow')
        .filter({ has: page.getByText(name, { exact: true }) })
}

/** Returns the link of the view `name` in the app's navigation. */
export function nav(page: Page, name: string): Locator {
    return page.getByRole('navigation', { name: 'Views' }).getByRole('link', { name })
}

export function badge(page: Page, name: string): Locator {
    return row(page, name).locator('.state-badge')
}

export function badges(page: Page, label: string): Locator {
    return page
        .locator('table.ftable .state-badge')
        .filter({ hasText: new RegExp(`^${label}$`) })
}

export function detail(page: Page): Locator {
    return page.getByRole('complementary', { name: 'Release detail' })
}

/** Hovers WARNED's state and waits for the tooltip that explains it. */
export async function openTooltip(page: Page): Promise<Locator> {
    await badge(page, WARNED).hover()
    const tooltip = page.locator('.tooltip')
    await expect(tooltip).toBeVisible()
    return tooltip
}

export async function startAll(page: Page, server: E2eServer): Promise<void> {
    await page.goto(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    await page.getByTestId('import-all').click()
}

/** Waits until the job of each of `names` is planned and in review. */
/** Waits until the home table lists none of `names`: an imported release leaves it. */
export async function expectLeft(page: Page, names: readonly string[]): Promise<void> {
    await expect(page.locator('table.ftable').first()).toBeVisible({
        timeout: PLANNING_MS,
    })
    for (const name of names) {
        await expect(row(page, name)).toHaveCount(0, { timeout: PLANNING_MS })
    }
}

export async function expectPlanned(
    page: Page,
    names: readonly string[] = IMPORTABLE,
): Promise<void> {
    for (const name of names) {
        await expect(badge(page, name)).toHaveText(SECTION, { timeout: PLANNING_MS })
    }
}

export async function reviewAll(page: Page, server: E2eServer): Promise<void> {
    await startAll(page, server)
    await expectPlanned(page)
}

/** Selects the rows of `names`, and opens the review of those in review. */
export async function reviewSelected(
    page: Page,
    names: readonly string[],
): Promise<void> {
    for (const name of names) {
        await row(page, name).getByRole('checkbox').check()
    }
    await page.getByTestId('review-selected').click()
    await expect(page.getByRole('heading', { name: 'Review', exact: true })).toBeVisible()
}

/** Returns each album of the server's library and its genres, in their order. */
export async function libraryAlbums(
    page: Page,
    server: E2eServer,
): Promise<{ album: string; genres: string[] }[]> {
    const response = await page.request.get(server.url('/e2e/albums'))
    const albums: unknown = await response.json()
    if (!Array.isArray(albums)) {
        throw new TypeError('the albums are no list')
    }
    return albums.map((album: unknown) => {
        if (
            typeof album !== 'object' ||
            album === null ||
            !('album' in album) ||
            typeof album.album !== 'string' ||
            !('genres' in album) ||
            !Array.isArray(album.genres)
        ) {
            throw new TypeError('an album has another shape')
        }
        return { album: album.album, genres: album.genres.map(String) }
    })
}

export async function openDetail(page: Page, name: string): Promise<Locator> {
    await row(page, name).locator('button.link').click()
    return detail(page)
}

/**
 * Collects the page's content security policy violations from its next load on.
 * A checkpoint sets a style attribute on a sentinel element, which the policy
 * refuses, so the sentinel's report shows that every earlier one has arrived.
 */
export async function watchViolations(page: Page): Promise<Violations> {
    await page.addInitScript(prefix => {
        document.addEventListener('securitypolicyviolation', event => {
            const text =
                event.target instanceof Element && event.target.id === 'csp-sentinel'
                    ? 'sentinel'
                    : `${event.violatedDirective} ${event.blockedURI}`
            console.error(prefix + text)
        })
    }, CSP_PREFIX)
    const reported: string[] = []
    const unprotected: string[] = []
    page.on('console', message => {
        const text = message.text()
        if (text.startsWith(CSP_PREFIX)) {
            reported.push(text.slice(CSP_PREFIX.length))
        }
    })
    page.on('response', response => {
        if (response.headers()['content-security-policy'] === undefined) {
            unprotected.push(response.url())
        }
    })
    return {
        unprotected,
        checkpoint: async () => {
            await page.evaluate(() => {
                const sentinel = document.createElement('div')
                sentinel.id = 'csp-sentinel'
                document.body.append(sentinel)
                sentinel.setAttribute('style', 'color: red')
            })
            await expect.poll(() => [...reported]).toEqual([SENTINEL])
            await page.evaluate(() => document.querySelector('#csp-sentinel')?.remove())
            reported.length = 0
        },
    }
}
