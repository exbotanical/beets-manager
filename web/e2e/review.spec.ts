import { readFile } from 'node:fs/promises'

import {
    badge,
    detail,
    expectLeft,
    openDetail,
    reviewAll,
    reviewSelected,
    row,
} from './app.ts'
import { expect, test } from './fixtures.ts'
import {
    FAILED_RELEASES,
    IMPORTABLE,
    INCOMPLETE,
    INFECTED,
    OVERRIDABLE,
    READY,
    READY_RELEASES,
    REPLACING,
    UNIDENTIFIED,
    UNIDENTIFIED_ID,
    UNIDENTIFIED_RELEASES,
    WARNED,
} from './names.ts'

import type { Locator, Page } from '@playwright/test'

const SHEET_HEAD = `albumartist = "Kraftwerk"
album = "Ralf und Florian"
year = 1973
label = "Philips"
catalognum = "6305 197"
albumtype = "album"
media = "Vinyl"
source = "bought on cassette"

[[tracks]]
disc = 1
number = 1
title = "Ananas"
`
const SECOND_TRACK = `
[[tracks]]
disc = 1
number = 2
title = "Kristallo"
`

test.beforeEach(async ({ page, server }) => {
    await reviewAll(page, server)
})

// The cancelled jobs planned each release, so each folder shows its cached plan.
async function expectFolderStates(page: Page): Promise<void> {
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText(
            READY_RELEASES.includes(name) ? 'checked' : 'check failed',
        )
    }
}

function override(pane: Locator, check: string): Locator {
    return pane.locator(`li.check[data-check="${check}"]`)
}

function paneTitle(page: Page): Locator {
    return detail(page).locator('.detail-title .name')
}

// Types `option` into the picker `label` of `scope`, and chooses it in the open list.
async function pick(scope: Locator, label: string, option: string): Promise<void> {
    await scope.getByLabel(label).fill(option)
    await scope.page().locator('.listbox .option', { hasText: option }).click()
}

test('the review groups the releases as ready, unidentified, and failed', async ({
    page,
}) => {
    const sections = [
        ...READY_RELEASES.map(name => [name, 'ready']),
        ...UNIDENTIFIED_RELEASES.map(name => [name, 'unidentified']),
        ...FAILED_RELEASES.map(name => [name, 'failed']),
    ]
    for (const [name = '', section = ''] of sections) {
        await expect(badge(page, name)).toHaveText(section)
    }
})

test('the detail opens beside the table and follows j, k, Enter, and Esc', async ({
    page,
}) => {
    const pane = await openDetail(page, READY)
    await expect(pane).toBeVisible()
    await expect(page.locator('.workspace[data-detail]')).toHaveCount(1)
    const paneBox = await pane.boundingBox()
    const tableBox = await page.locator('table.ftable').first().boundingBox()
    expect(paneBox?.x).toBeGreaterThanOrEqual(
        (tableBox?.x ?? 0) + (tableBox?.width ?? 0) - 1,
    )
    await row(page, READY).locator('button.link').click()
    await expect(pane).toBeHidden()
    // The row that was opened stays current, so j moves to the one after it.
    const index = IMPORTABLE.indexOf(READY)
    await page.keyboard.press('j')
    await expect(row(page, IMPORTABLE[index + 1] ?? '')).toHaveAttribute(
        'aria-current',
        'true',
    )
    await page.keyboard.press('Enter')
    await expect(paneTitle(page)).toHaveText(IMPORTABLE[index + 1] ?? '')
    await page.keyboard.press('j')
    await expect(paneTitle(page)).toHaveText(IMPORTABLE[index + 2] ?? '')
    await page.keyboard.press('k')
    await expect(paneTitle(page)).toHaveText(IMPORTABLE[index + 1] ?? '')
    await page.keyboard.press('Escape')
    await expect(pane).toBeHidden()
})

test('a justified override readies a failed check, and malware offers no override', async ({
    page,
}) => {
    const decode = override(await openDetail(page, OVERRIDABLE), 'decode')
    await expect(decode.getByRole('textbox', { name: 'Justification' })).toHaveValue(/.+/)
    await decode.getByRole('switch').click()
    await expect(badge(page, OVERRIDABLE)).toHaveText('ready')
    const malware = override(await openDetail(page, INFECTED), 'malware')
    await expect(malware).toHaveCount(1)
    await expect(malware.getByRole('switch')).toHaveCount(0)
    await expect(malware.getByRole('textbox')).toHaveCount(0)
})

test('a review state and a check status explain themselves in a tooltip', async ({
    page,
}) => {
    await badge(page, OVERRIDABLE).hover()
    await expect(page.getByRole('tooltip')).toContainText('Audio decoding failed:')
    await page.mouse.move(0, 0)
    const pane = await openDetail(page, OVERRIDABLE)
    // A tooltip closes when its trigger scrolls, and the detail's content that loads
    // last can scroll the pane, so the status is focused again until its tooltip shows.
    const status = override(pane, 'decode').locator('.check-status')
    await status.scrollIntoViewIfNeeded()
    await expect(async () => {
        await status.blur()
        await status.focus()
        await expect(page.getByRole('tooltip')).toContainText(
            'The check failed: 51 damaged frames in 01.flac. An override accepts it.',
            { timeout: 1000 },
        )
    }).toPass()
})

test('a failed row reads one formatted line per failing check, its file in code', async ({
    page,
}) => {
    const reason = row(page, OVERRIDABLE).locator('.release-reason')
    await expect(reason.locator('.reason-line')).toHaveText([
        'Audio decoding: 51 damaged frames in 01.flac',
    ])
    await expect(reason.locator('code')).toHaveText('01.flac')
})

test('a failed match reads as its similarity, in a badge, below the threshold', async ({
    page,
}) => {
    const pane = await openDetail(page, UNIDENTIFIED)
    const failure = 'Best match 38.3%, below the 75% threshold'
    const detail = override(pane, 'match').getByTestId('check-detail')
    await expect(detail).toHaveText(failure)
    await expect(detail.getByTestId('badge')).toHaveAttribute('data-tone', 'danger')
    await expect(pane.getByTestId('reason').locator('.reason-line')).toHaveText([
        `Metadata match: ${failure}`,
        'Track completeness: Blocked by Metadata match',
        'Library conflict: Blocked by Metadata match',
    ])
})

test('a failed completeness lists the missing tracks and how many are present', async ({
    page,
}) => {
    const completeness = override(await openDetail(page, INCOMPLETE), 'completeness')
    await expect(completeness.getByTestId('check-detail')).toHaveText('2 of 3 present')
    await expect(completeness.getByTestId('missing-tracks').locator('li')).toHaveText([
        'disc 1, track 3: Reprise',
    ])
})

test('an album that enters the library after the plan skips the import, which says why', async ({
    page,
    server,
}) => {
    const albumId = String(await server.addAlbum('Steve Reich', 'Drumming', 1974))
    await reviewSelected(page, [READY])
    await page.getByTestId('import-ready').click()
    await expect(badge(page, READY)).toHaveText('skipped', { timeout: 60_000 })
    const reason = `beets skipped it as a duplicate: the library has Steve Reich - Drumming (1974), album ${albumId}`
    await expect(row(page, READY).locator('.release-reason')).toHaveText(reason)
    // The job has ended, so its row opens the folder's detail, which shows its reason.
    await row(page, READY).locator('button.link').click()
    const pane = page.getByRole('complementary', { name: 'Folder detail' })
    await expect(pane.getByTestId('folder-reason')).toHaveText(reason)
})

test('Import incomplete readies a release with a missing track', async ({ page }) => {
    const completeness = override(await openDetail(page, INCOMPLETE), 'completeness')
    await expect(completeness).toContainText('Import incomplete')
    await expect(completeness.getByRole('textbox')).toHaveCount(0)
    await completeness.getByRole('switch').click()
    await expect(badge(page, INCOMPLETE)).toHaveText('ready')
})

test('the best candidate below the threshold is used, which forces the match to it', async ({
    page,
}) => {
    const pane = await openDetail(page, UNIDENTIFIED)
    await pane.getByTestId('match').getByTestId('use-candidate').click()
    await expect(badge(page, UNIDENTIFIED)).toHaveText(/^(failed|ready)$/)
})

test('an ID identifies an unidentified release', async ({ page }) => {
    const form = (await openDetail(page, UNIDENTIFIED)).locator('form.identify')
    await form.getByRole('textbox').fill(UNIDENTIFIED_ID)
    await form.getByRole('button', { name: 'Identify' }).click()
    await expect(badge(page, UNIDENTIFIED)).toHaveText('ready')
})

test('a release sheet identifies an unidentified release once it lists its tracks', async ({
    page,
}) => {
    const pane = await openDetail(page, UNIDENTIFIED)
    await pane.getByRole('button', { name: 'Describe by hand' }).click()
    const sheet = pane.getByLabel('Release sheet')
    await expect(sheet).not.toHaveValue('')
    await sheet.fill(SHEET_HEAD + SECOND_TRACK)
    await pane.getByRole('button', { name: 'Save the description' }).click()
    await expect(pane.locator('.manual .error li').first()).toBeVisible()
    await sheet.fill(SHEET_HEAD)
    await pane.getByRole('button', { name: 'Save the description' }).click()
    await expect(sheet).toBeHidden()
    await expect(badge(page, UNIDENTIFIED)).toHaveText('ready')
})

/** Sets the genres of the release `name` in its detail, then closes the detail. */
async function setGenres(page: Page, name: string, genres: string[]): Promise<void> {
    const pane = await openDetail(page, name)
    await expect(paneTitle(page)).toHaveText(name)
    const chips = pane.locator('.chips-input .chip')
    for (let count = await chips.count(); count > 0; count -= 1) {
        await chips.first().locator('.chip-remove').click()
        await expect(chips).toHaveCount(count - 1)
    }
    for (const genre of genres) {
        await pick(pane, 'Genres', genre)
        await expect(chips.filter({ hasText: genre })).toHaveCount(1)
    }
    await pane.getByTestId('close').click()
    await expect(pane).toBeHidden()
}

function genre(editor: Locator, name: string): Locator {
    return editor.getByTestId(`genre-${name}`)
}

test('the bulk editor sets a category and genres on every selected release, and Undo reverts it', async ({
    page,
}) => {
    await setGenres(page, READY, ['Zeuhl', 'Ambient'])
    await setGenres(page, WARNED, [])
    await setGenres(page, REPLACING, [])
    for (const name of [READY, WARNED, REPLACING]) {
        await row(page, name).getByRole('checkbox').check()
    }
    const editor = page.getByTestId('bulk-editor')
    await expect(editor.getByRole('heading', { level: 2 })).toHaveText(
        'Editing 3 releases',
    )
    await expect(genre(editor, 'Zeuhl')).toHaveAttribute('aria-checked', 'mixed')
    await expect(genre(editor, 'Zeuhl')).toContainText('1 of 3')
    // A typed category is new to the run, so no selected release has it yet.
    const category = editor.getByTestId('bulk-category').getByLabel('Category')
    await category.fill('Kosmische')
    await category.press('Enter')
    await genre(editor, 'Zeuhl').click()
    await editor
        .getByTestId('bulk-genres')
        .getByRole('combobox', { name: 'Genres' })
        .fill('Krautrock')
    await page.locator('.listbox .option', { hasText: 'Krautrock' }).click()
    await expect(editor.getByTestId('bulk-pending').locator('li')).toHaveText([
        'Category → Kosmische on 3 releases',
        'Add Zeuhl to 2 releases',
        'Add Krautrock to 3 releases',
    ])
    await editor.getByTestId('bulk-apply').click()
    await expect(genre(editor, 'Zeuhl')).toHaveAttribute('aria-checked', 'true')
    await expect(genre(editor, 'Krautrock')).toContainText('3 of 3')
    await expect(genre(editor, 'Ambient')).toHaveAttribute('aria-checked', 'mixed')
    await expect(category).toHaveValue('Kosmische')
    await genre(editor, 'Krautrock').click()
    await expect(editor.getByTestId('bulk-pending')).toHaveText(
        'Remove Krautrock from 3 releases',
    )
    await editor.getByTestId('bulk-apply').click()
    await expect(genre(editor, 'Krautrock')).toHaveCount(0)
    await editor.getByTestId('undo').click()
    await expect(genre(editor, 'Krautrock')).toHaveAttribute('aria-checked', 'true')
    await expect(genre(editor, 'Zeuhl')).toHaveAttribute('aria-checked', 'true')
})

// Records the body of each choice that the page sends.
function sentChoices(page: Page): unknown[] {
    const bodies: unknown[] = []
    page.on('request', request => {
        if (request.method() === 'PUT' && request.url().endsWith('/choice')) {
            const body: unknown = request.postDataJSON()
            bodies.push(body)
        }
    })
    return bodies
}

test('Enter on a highlighted category sends that category alone', async ({ page }) => {
    const category = (await openDetail(page, READY)).getByLabel('Category')
    const bodies = sentChoices(page)
    await category.fill('e')
    await page.keyboard.press('ArrowDown')
    const highlighted = (
        await page.locator('.listbox .option[data-highlighted]').innerText()
    ).trim()
    await page.keyboard.press('Enter')
    await category.blur()
    await expect(category).toHaveValue(highlighted)
    expect(bodies).toEqual([expect.objectContaining({ category: highlighted })])
})

test('Enter with no listed category sends the typed text', async ({ page }) => {
    const category = (await openDetail(page, READY)).getByLabel('Category')
    const bodies = sentChoices(page)
    await category.fill('Kosmische')
    await expect(page.locator('.listbox .option')).toHaveCount(0)
    await page.keyboard.press('Enter')
    await category.blur()
    await expect(category).toHaveValue('Kosmische')
    expect(bodies).toEqual([expect.objectContaining({ category: 'Kosmische' })])
})

test('a click on a listed category sends that category alone', async ({ page }) => {
    const category = (await openDetail(page, READY)).getByLabel('Category')
    const bodies = sentChoices(page)
    await category.fill('Ele')
    await page.locator('.listbox .option', { hasText: 'Electronic' }).click()
    await category.blur()
    await expect(category).toHaveValue('Electronic')
    expect(bodies).toEqual([expect.objectContaining({ category: 'Electronic' })])
})

test('Enter on a highlighted category in the bulk editor sets that category', async ({
    page,
}) => {
    await row(page, READY).getByRole('checkbox').check()
    await row(page, WARNED).getByRole('checkbox').check()
    const bulk = page.getByTestId('bulk-editor').getByTestId('bulk-category')
    const category = bulk.getByLabel('Category')
    await category.fill('e')
    await page.keyboard.press('ArrowDown')
    const highlighted = (
        await page.locator('.listbox .option[data-highlighted]').innerText()
    ).trim()
    await page.keyboard.press('Enter')
    await category.blur()
    await page.getByTestId('bulk-apply').click()
    await expect(page.getByTestId('bulk-pending')).toHaveCount(0)
    await page.getByTestId('bulk-clear').click()
    await expect((await openDetail(page, READY)).getByLabel('Category')).toHaveValue(
        highlighted,
    )
})

test('the bulk editor overrides each check on the releases it failed, and lists malware without one', async ({
    page,
}) => {
    for (const name of [OVERRIDABLE, INCOMPLETE, INFECTED]) {
        await row(page, name).getByRole('checkbox').check()
    }
    const editor = page.getByTestId('bulk-editor')
    const decode = editor.getByTestId('bulk-override-decode')
    await expect(decode).toContainText('failed in 1 of 3')
    await expect(decode.getByRole('textbox')).not.toHaveValue('')
    await expect(editor.getByTestId('bulk-override-malware')).toContainText(INFECTED)
    await expect(
        editor.getByTestId('bulk-override-malware').getByRole('checkbox'),
    ).toHaveCount(0)
    await editor.getByTestId('override-all-decode').click()
    await editor.getByTestId('override-all-completeness').click()
    await editor.getByTestId('bulk-apply').click()
    await expect(badge(page, OVERRIDABLE)).toHaveText('ready')
    await expect(badge(page, INCOMPLETE)).toHaveText('ready')
    await expect(badge(page, INFECTED)).toHaveText('failed')
})

test('Show all changes lists the tags in both views, the library fields, the files, and the replaced album', async ({
    page,
}) => {
    const pane = await openDetail(page, REPLACING)
    await pane.getByTestId('show-changes').click()
    await pane.getByTestId('toggle-files').click()
    const genres = pane
        .getByTestId('tag-row')
        .filter({ has: page.locator('th', { hasText: /^genres$/ }) })
        .first()
    await expect(genres).toHaveAttribute('data-change', 'added')
    await expect(genres.locator('ins')).toContainText('Minimalism')
    await pane.getByTestId('tag-view-raw').click()
    await expect(
        pane
            .getByTestId('tag-row')
            .locator('th', { hasText: /^GENRE$/ })
            .first(),
    ).toBeVisible()
    await expect(
        pane.getByTestId('diff-fields').locator('dt', { hasText: /^category$/ }),
    ).toHaveCount(1)
    const images = pane.getByTestId('diff-images')
    await expect(images.locator('li', { hasText: 'back.png' })).toHaveCount(1)
    await expect(
        images.locator('li[data-change="removed"]', { hasText: 'notes.txt' }),
    ).toHaveCount(1)
    await expect(pane.getByTestId('diff-replacement')).toBeVisible()
    const ready = await openDetail(page, READY)
    await ready.getByTestId('show-changes').click()
    await ready.getByTestId('toggle-files').click()
    await expect(ready.getByTestId('stripped').first()).toContainText('ID3v1')
})

test('Review selected imports the selected ready releases alone', async ({ page }) => {
    const replaced = page.waitForResponse(response => response.url().endsWith('/choice'))
    await (await openDetail(page, REPLACING)).getByTestId('replace').check()
    await replaced
    await reviewSelected(page, [READY, REPLACING, INFECTED])
    const included = page.locator('.review-item')
    await expect(included).toHaveCount(2)
    await expect(included.filter({ hasText: 'Replaces' })).toHaveCount(1)
    await expect(page.getByTestId('unready')).toContainText(INFECTED)
    await page.getByTestId('import-ready').click()
    await expectLeft(page, [READY, REPLACING])
    await expect(badge(page, WARNED)).toHaveText('ready')
    await expect(badge(page, INFECTED)).toHaveText('failed')
})

test('after Cancel all, a failed folder shows its cached failing check and its files', async ({
    page,
}) => {
    await page.getByTestId('cancel-all').click()
    await expect(badge(page, OVERRIDABLE)).toHaveText('cancelled')
    await row(page, OVERRIDABLE).locator('button.link').click()
    const pane = page.getByRole('complementary', { name: 'Folder detail' })
    const decode = pane.locator('li.check[data-check="decode"]')
    await expect(decode).toHaveAttribute('data-status', 'fail')
    await expect(decode).toContainText('Audio decoding')
    await expect(
        pane.getByTestId('files').locator('tr[data-kind="audio"]').first(),
    ).toBeVisible()
})

test('Cancel all imports nothing, the jobs stay cancelled, and Clear finished shows the folders', async ({
    page,
    server,
}) => {
    const before = await readFile(server.configFile, 'utf8')
    await page.getByTestId('cancel-all').click()
    for (const name of IMPORTABLE) {
        await expect(badge(page, name)).toHaveText('cancelled')
    }
    await page.reload()
    await expect(badge(page, READY)).toHaveText('cancelled')
    await page.getByTestId('clear-finished').click()
    await expectFolderStates(page)
    await expect(page.getByTestId('clear-finished')).toBeDisabled()
    expect(await readFile(server.configFile, 'utf8')).toBe(before)
})
