import { badge, detail, openDetail, reviewAll } from './app.ts'
import { expect, test } from './fixtures.ts'
import { CHECKS, REVIEW_ROWS } from './model.ts'
import { INCOMPLETE, UNIDENTIFIED, UNIDENTIFIED_ID } from './names.ts'

import type { Action } from './model.ts'
import type { Locator, Page, Request } from '@playwright/test'

// The controls of a detail that only show or copy something, and change no job.
const INSPECT_TESTS = new Set(['previous', 'next', 'close', 'copy', 'show-changes'])
const INSPECT_PREFIXES = ['findings-', 'passed-checks']
const CONTROLS = 'button, input, textarea, [role="switch"], [role="combobox"]'

test.beforeEach(async ({ page, server }) => {
    await reviewAll(page, server)
})

/**
 * Returns the action of each visible control of the detail `pane`, after it opens
 * every disclosure that hides one; a control that is neither an action of the
 * model nor an inspecting control is `unknown:` and its HTML.
 */
async function actions(pane: Locator): Promise<string[]> {
    const passed = pane.getByTestId('passed-checks')
    if (
        (await passed.count()) > 0 &&
        (await passed.getAttribute('aria-expanded')) !== 'true'
    ) {
        await passed.click()
    }
    const found = new Set<string>()
    for (const control of await pane.locator(CONTROLS).all()) {
        if (await control.isVisible()) {
            const action = await actionOf(control)
            if (action !== null) {
                found.add(action)
            }
        }
    }
    return [...found].sort()
}

async function actionOf(control: Locator): Promise<null | string> {
    return control.evaluate(
        (element, inspect) => {
            const data = element instanceof HTMLElement ? element.dataset : {}
            const test = data.test ?? ''
            const within = (name: string): boolean =>
                element.closest(`[data-test="${name}"]`) !== null
            if (
                inspect.tests.includes(test) ||
                inspect.prefixes.some(prefix => test.startsWith(prefix))
            ) {
                return null
            }
            if (test === 'use-candidate') {
                return within('match') ? 'use-match' : 'use-other'
            }
            if (within('identify-form')) {
                return 'identify'
            }
            if (within('category-row')) {
                return 'category'
            }
            if (within('genres-row')) {
                return 'genres'
            }
            const override = element.closest('[data-check]')
            if (
                element.closest('.override') !== null &&
                override instanceof HTMLElement
            ) {
                return `override:${override.dataset.check ?? ''}`
            }
            if (test.startsWith('rerun-') && test !== 'rerun-all') {
                return `rerun:${test.slice('rerun-'.length)}`
            }
            if (['describe', 'match-another', 'replace', 'rerun-all'].includes(test)) {
                return test
            }
            return `unknown:${element.outerHTML.slice(0, 120)}`
        },
        { tests: [...INSPECT_TESTS], prefixes: INSPECT_PREFIXES },
    )
}

function sorted(list: readonly Action[]): string[] {
    return [...new Set(list)].sort()
}

/** Collects the requests of `page` whose URL path ends in `suffix`. */
function requests(page: Page, suffix: string): Request[] {
    const sent: Request[] = []
    page.on('request', request => {
        if (new URL(request.url()).pathname.endsWith(suffix)) {
            sent.push(request)
        }
    })
    return sent
}

for (const row of REVIEW_ROWS) {
    test.describe(`${row.section}: ${row.release}`, () => {
        test('the detail offers exactly the actions of its state', async ({ page }) => {
            const pane = await openDetail(page, row.release)
            await expect(badge(page, row.release)).toHaveText(row.section)
            await expect(pane.getByRole('heading', { name: /^Checks/ })).toBeVisible()
            expect(await actions(pane)).toEqual(sorted(row.actions))
        })

        test('the best candidate shows its label, its note, and the others', async ({
            page,
        }) => {
            const pane = await openDetail(page, row.release)
            const match = pane.getByTestId('match')
            if (row.match === null) {
                await expect(pane.getByRole('heading', { name: /^Checks/ })).toBeVisible()
                await expect(match).toHaveCount(0)
            } else {
                await expect(match.locator('dt')).toHaveText(row.match.label)
                const note = match.getByTestId('match-note')
                await (row.match.note === null
                    ? expect(note).toHaveCount(0)
                    : expect(note).toHaveText(row.match.note))
            }
            await expect(pane.getByTestId('others').getByTestId('candidate')).toHaveCount(
                row.others,
            )
        })

        test('Re-run all checks plans the release again, back to its state', async ({
            page,
        }) => {
            const pane = await openDetail(page, row.release)
            const rerun = pane.getByRole('button', { name: 'Re-run all checks' })
            await expect(rerun).toHaveText('Re-run all checks')
            const response = page.waitForResponse(r => r.url().endsWith('/rerun'))
            await rerun.click()
            expect((await response).status()).toBe(204)
            await expect(badge(page, row.release)).toHaveText(row.section)
            await expect(pane.getByRole('heading', { name: /^Checks/ })).toBeVisible()
        })
    })
}

test('every check of the model is a check of a plan', async ({ page }) => {
    const pane = await openDetail(page, INCOMPLETE)
    await pane.getByTestId('passed-checks').click()
    const names = await pane
        .locator('li.check[data-check]')
        .evaluateAll(items =>
            items.map(item => (item instanceof HTMLElement ? item.dataset.check : null)),
        )
    expect(names.sort()).toEqual([...CHECKS].sort())
})

test('another candidate matches a failed release, which still lists the candidate it had', async ({
    page,
}) => {
    const pane = await openDetail(page, INCOMPLETE)
    const other = pane.getByTestId('others').getByTestId('candidate').first()
    const summary = (await other.locator('.candidate-text').innerText()).trim()
    const releaseId = await other.getByTestId('release-id').innerText()
    const response = page.waitForResponse(r => r.url().endsWith('/identify'))
    await other.getByTestId('use-candidate').click()
    expect((await response).status()).toBe(204)
    await expect(pane.getByTestId('match-notice')).toContainText('Matched to')
    await expect(pane.getByTestId('match').getByTestId('release-id')).toHaveText(
        releaseId,
    )
    await expect(pane.getByTestId('match').getByTestId('match-note')).toHaveText(
        'chosen by ID',
    )
    const earlier = pane.getByTestId('others').getByTestId('release-id')
    await expect(earlier.filter({ hasText: 'rel-in-c' })).toHaveCount(1)
    // Matched to a release that lists only the tracks it has, it is ready to edit.
    await expect(badge(page, INCOMPLETE)).toHaveText('ready')
    await expect(pane.locator('.eyebrow')).toHaveText('ready')
    await expect(pane.getByTestId('others').getByTestId('use-candidate')).toHaveCount(2)
    expect(summary).not.toBe('')
})

test('a re-run of an identified release keeps the release it was matched to', async ({
    page,
}) => {
    const pane = await openDetail(page, INCOMPLETE)
    const other = pane.getByTestId('others').getByTestId('candidate').first()
    const releaseId = await other.getByTestId('release-id').innerText()
    await other.getByTestId('use-candidate').click()
    await expect(pane.getByTestId('match').getByTestId('release-id')).toHaveText(
        releaseId,
    )
    await pane.getByRole('button', { name: 'Re-run all checks' }).click()
    await expect(pane.getByRole('heading', { name: /^Checks/ })).toBeVisible()
    await expect(pane.getByTestId('match').getByTestId('release-id')).toHaveText(
        releaseId,
    )
})

test('while a change is sent, the detail sends no other, and then shows the result', async ({
    page,
}) => {
    const pane = await openDetail(page, INCOMPLETE)
    const sent = requests(page, '/identify')
    // The identify request waits at the browser until `opened`.
    let opened = false
    await page.route('**/identify', async route => {
        await expect.poll(() => opened, { timeout: 15_000 }).toBe(true)
        await route.continue()
    })
    const use = pane.getByTestId('others').getByTestId('use-candidate')
    await use.first().click()
    await expect(use.first()).toBeDisabled()
    await expect(use.last()).toBeDisabled()
    await expect(pane.getByRole('button', { name: 'Re-run all checks' })).toBeDisabled()
    opened = true
    await expect(pane.getByTestId('match-notice')).toContainText('Matched to')
    await expect(use.first()).toBeEnabled()
    expect(sent).toHaveLength(1)
})

test('an ID that matches no release says so, and keeps the candidates of the search', async ({
    page,
}) => {
    const pane = await openDetail(page, UNIDENTIFIED)
    const form = pane.getByTestId('identify-form')
    await form.getByRole('textbox').fill('rel-none')
    const response = page.waitForResponse(r => r.url().endsWith('/identify'))
    await form.getByRole('button', { name: 'Identify' }).click()
    expect((await response).status()).toBe(204)
    await expect(pane.getByTestId('match-notice')).toHaveText(
        'No release matched the ID.',
    )
    await expect(form.getByRole('textbox')).toHaveValue('')
    await expect(badge(page, UNIDENTIFIED)).toHaveText('unidentified')
    await expect(pane.getByTestId('others').getByTestId('candidate')).not.toHaveCount(0)
})

test('an ID identifies an unidentified release, which then reads as its match', async ({
    page,
}) => {
    const pane = await openDetail(page, UNIDENTIFIED)
    const form = pane.getByTestId('identify-form')
    await form.getByRole('textbox').fill(UNIDENTIFIED_ID)
    const response = page.waitForResponse(r => r.url().endsWith('/identify'))
    await form.getByRole('button', { name: 'Identify' }).click()
    expect((await response).status()).toBe(204)
    await expect(badge(page, UNIDENTIFIED)).toHaveText('ready')
    await expect(detail(page).getByTestId('match-notice')).toContainText(
        'Ralf und Florian',
    )
    await expect(detail(page).getByTestId('match').locator('dt')).toHaveText('Match')
})
