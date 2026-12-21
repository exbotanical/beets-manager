import { expect } from '@playwright/test'

import { READY, WARNED } from './names.ts'

import type { E2eServer } from './server.ts'
import type { Locator, Page } from '@playwright/test'

const CSP_PREFIX = 'CSP:'
// How long a run may plan: every worker's server plans its releases at once.
const PLANNING_MS = 30_000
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

export function badge(page: Page, name: string): Locator {
    return row(page, name).locator('.state-badge')
}

export function badges(page: Page, label: string): Locator {
    return page
        .locator('table.ftable .state-badge')
        .filter({ hasText: new RegExp(`^${label}$`) })
}

// The full text of WARNED's destination, which its column cuts while a detail is open.
export const WARNED_DESTINATION = 'Steve Reich/Music for 18 Musicians'

export function detail(page: Page): Locator {
    return page.getByRole('complementary', { name: 'Release detail' })
}

/** Hovers WARNED's cut destination and waits for its tooltip; a detail must be open. */
export async function openTooltip(page: Page): Promise<Locator> {
    await row(page, WARNED).getByTestId('destination').hover()
    const tooltip = page.locator('.tooltip')
    await expect(tooltip).toContainText(WARNED_DESTINATION)
    return tooltip
}

export async function startAll(page: Page, server: E2eServer): Promise<void> {
    await page.goto(server.url('/'))
    await expect(row(page, READY)).toBeVisible()
    await page.getByTestId('import-all').click()
}

/** Waits until the run has planned its releases and offers its review. */
export async function expectReview(page: Page): Promise<void> {
    await expect(page.getByRole('link', { name: 'Review' })).toBeVisible({
        timeout: PLANNING_MS,
    })
}

export async function reviewAll(page: Page, server: E2eServer): Promise<void> {
    await startAll(page, server)
    await expectReview(page)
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
