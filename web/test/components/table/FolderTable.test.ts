import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import { nextTick } from 'vue'

import FolderTable from '../../../src/components/table/FolderTable.vue'
import { damaged, jobSummary, readyRelease, stopped } from '../../support/views'

import type { JobState } from '../../../src/api/events'
import type { TableRow } from '../../../src/components/table/rows'

function row(id: string, name: string, fields: Partial<TableRow> = {}): TableRow {
    return {
        id,
        name,
        notUtf8: false,
        rawName: null,
        folderState: 'pending',
        reason: null,
        job: null,
        progress: null,
        queueKnown: true,
        ...fields,
    }
}

const ROWS: TableRow[] = [
    row('a', 'Drumming', { folderState: 'accepted' }),
    row('b', 'Different Trains'),
    row('c', 'Drone notes', { folderState: 'rejected', reason: { kind: 'no_audio' } }),
    row('d', '<img src=x onerror=alert(1)>', {
        folderState: 'failed',
        reason: stopped('decode', 'Audio decoding', damaged('01.flac', 51)),
    }),
    row('e', 'Hosianna Mantra', {
        folderState: 'skipped',
        reason: { kind: 'damaged_cache', file: '/cache/e.json' },
    }),
    row('f', 'Café', { notUtf8: true, rawName: String.raw`Caf\xe9` }),
]

// Each test's table listens for keys on the window, so none outlives its test.
enableAutoUnmount(afterEach)

function table(rows = ROWS, attached = false) {
    return mount(FolderTable, {
        props: { rows },
        ...(attached ? { attachTo: document.body } : {}),
    })
}

function withJob(id: string, state: JobState): TableRow {
    return row(id, `Release ${id}`, { job: jobSummary(readyRelease(id), { state }) })
}

async function press(key: string): Promise<void> {
    globalThis.dispatchEvent(new KeyboardEvent('keydown', { key }))
    await nextTick()
}

function focusedTest(): string | undefined {
    const focused = document.activeElement
    return focused instanceof HTMLElement ? focused.dataset.test : undefined
}

function shown(wrapper: ReturnType<typeof table>): (string | undefined)[] {
    return wrapper
        .findAll('tr')
        .map(tableRow => tableRow.attributes('data-test'))
        .filter(test => test?.startsWith('row-'))
}

describe('FolderTable', () => {
    it('sorts by a column on a click on its header, and says so', async () => {
        const wrapper = mount(FolderTable, {
            props: {
                'rows': ROWS,
                'order': null,
                'onUpdate:order': async (order: unknown) =>
                    wrapper.setProps({ order: order as never }),
            },
        })
        const header = wrapper.get('th.c-release')
        await wrapper.get('[data-test=sort-name]').trigger('click')
        const ascending = [header.attributes('aria-sort'), shown(wrapper)]
        await wrapper.get('[data-test=sort-name]').trigger('click')
        expect([ascending, header.attributes('aria-sort'), shown(wrapper)]).toEqual([
            ['ascending', ['row-d', 'row-f', 'row-b', 'row-a']],
            'descending',
            ['row-a', 'row-b', 'row-f', 'row-d'],
        ])
    })

    it('pages the rows fifty at a time, Previous and Next disabled at the ends', async () => {
        const many = Array.from({ length: 120 }, (_, index) =>
            row(`r${String(index)}`, `Release ${String(index).padStart(3, '0')}`),
        )
        const wrapper = table(many)
        const previous = wrapper.get('[data-test=page-previous]')
        const next = wrapper.get('[data-test=page-next]')
        const pages: [number, string | undefined, string, boolean, boolean][] = []
        const record = (): void => {
            pages.push([
                shown(wrapper).length,
                shown(wrapper)[0],
                wrapper.get('[data-test=page-status]').text(),
                previous.attributes('disabled') !== undefined,
                next.attributes('disabled') !== undefined,
            ])
        }
        record()
        await next.trigger('click')
        record()
        await next.trigger('click')
        record()
        expect(pages).toEqual([
            [50, 'row-r0', '1–50 of 120 · page 1 of 3', true, false],
            [50, 'row-r50', '51–100 of 120 · page 2 of 3', false, false],
            [20, 'row-r100', '101–120 of 120 · page 3 of 3', false, true],
        ])
    })

    it('starts a new filter on the first page', async () => {
        const many = Array.from({ length: 60 }, (_, index) =>
            row(`r${String(index)}`, `Release ${String(index)}`),
        )
        const wrapper = table(many)
        await wrapper.get('[data-test=page-next]').trigger('click')
        await wrapper.get('input[type=search]').setValue('Release')
        expect(shown(wrapper)[0]).toBe('row-r0')
    })

    it('turns the page when j moves past its last row', async () => {
        const many = Array.from({ length: 55 }, (_, index) =>
            row(`r${String(index)}`, `Release ${String(index)}`),
        )
        const wrapper = table(many, true)
        for (let count = 0; count < 51; count += 1) {
            await press('j')
        }
        expect([
            wrapper.get('[data-test=page-status]').text(),
            wrapper.get('[aria-current]').attributes('data-test'),
        ]).toEqual(['51–55 of 55 · page 2 of 2', 'row-r50'])
        wrapper.unmount()
    })

    it.each([
        ['Dr', ['a']],
        ['trains', ['b']],
        ['', ['a', 'b', 'd', 'f']],
    ])(
        'the filter %j shows the importable rows whose names contain it',
        async (filter, ids) => {
            const wrapper = table()
            await wrapper.get('input[type=search]').setValue(filter)
            expect(shown(wrapper)).toEqual(ids.map(id => `row-${id}`))
        },
    )

    it('selects only the matching rows that can be imported', async () => {
        const wrapper = table()
        await wrapper.get('input[type=search]').setValue('dr')
        await wrapper.get('[data-test=select-matching]').trigger('click')
        await wrapper.get('[data-test=import-selected]').trigger('click')
        expect(wrapper.emitted('import')).toEqual([[['a']]])
    })

    it('marks the header checkbox checked, mixed, or unchecked, and toggles the matching rows', async () => {
        const wrapper = table()
        const header = wrapper.get('[data-test=select-matching]')
        const state = () => header.attributes('aria-checked')
        const checked = () => wrapper.findAll('tbody [aria-checked=true]').length
        const none = state()
        await wrapper.get('[data-test=select-a]').trigger('click')
        const some = state()
        await header.trigger('click')
        const all = [state(), checked()]
        await header.trigger('click')
        expect([none, some, all, state(), checked()]).toEqual([
            'false',
            'mixed',
            ['true', 4],
            'false',
            0,
        ])
    })

    it('disables the header checkbox while no row matches the filter', async () => {
        const wrapper = table()
        await wrapper.get('input[type=search]').setValue('no such name')
        expect(wrapper.get('[data-test=select-matching]').attributes('disabled')).toBe('')
    })

    it('imports every row that can be imported, the filter notwithstanding', async () => {
        const wrapper = table()
        await wrapper.get('input[type=search]').setValue('trains')
        await wrapper.get('[data-test=import-all]').trigger('click')
        expect(wrapper.emitted('import')).toEqual([[['a', 'b', 'd', 'f']]])
    })

    it.each(['a', 'b', 'd'])(
        'a click on the name of row %s opens its detail and imports nothing',
        async id => {
            const wrapper = table()
            await wrapper.get(`[data-test=name-${id}]`).trigger('click')
            expect([wrapper.emitted('open'), wrapper.emitted('import')]).toEqual([
                [[id]],
                undefined,
            ])
        },
    )

    it.each(['c', 'e'])(
        'a click on the name of the refused row %s opens its detail',
        async id => {
            const wrapper = table()
            await wrapper.get('[data-test=not-importable]').trigger('click')
            await wrapper.get(`[data-test=name-${id}]`).trigger('click')
            expect(wrapper.emitted('open')).toEqual([[id]])
        },
    )

    it('opens the detail of the current folder row on Enter', async () => {
        const wrapper = table(ROWS, true)
        await press('j')
        await press('Enter')
        expect(wrapper.emitted('open')).toEqual([['a']])
        wrapper.unmount()
    })

    it('groups the rejected and skipped rows, closed, with disabled checkboxes', async () => {
        const wrapper = table()
        const trigger = wrapper.get('[data-test=not-importable]')
        const closed = wrapper.find('[data-test=row-c]').exists()
        await trigger.trigger('click')
        expect([
            trigger.text(),
            closed,
            wrapper.get<HTMLInputElement>('[data-test=select-c]').element.disabled,
            wrapper.get<HTMLInputElement>('[data-test=select-e]').element.disabled,
        ]).toEqual(['Not importable (2)', false, true, true])
    })

    it('selects a range with a shift-click', async () => {
        const wrapper = table()
        await wrapper.get('[data-test=select-a]').trigger('click')
        await wrapper.get('[data-test=select-f]').trigger('click', { shiftKey: true })
        expect(wrapper.emitted('update:selected')?.at(-1)).toEqual([['a', 'b', 'd', 'f']])
    })

    it('marks a name that is not UTF-8 and shows its bytes on hover', () => {
        const badge = table().get('[data-test=row-f] [data-test=not-utf8]')
        expect(badge.attributes('title')).toBe(String.raw`bytes: Caf\xe9`)
    })

    it.each([
        ['import-selected', 'Select a folder that has no job in the queue to queue it.'],
        [
            'review-selected',
            'Select a release that is ready, unidentified, or failed to review it.',
        ],
        ['cancel-selected', 'Select a job that has not begun importing to cancel it.'],
        ['cancel-all', 'No job waits, plans, or is in review.'],
        ['clear-finished', 'No job has ended.'],
    ])(
        'renders %s disabled without a job or a selection, and says why',
        (test, reason) => {
            const button = table().get(`[data-test=${test}]`)
            const described = button.attributes('aria-describedby') ?? ''
            expect([
                button.attributes('disabled'),
                table().find(`[data-test=${test}-reason]`).text(),
                described === '' ? null : 'described',
            ]).toEqual(['', reason, 'described'])
        },
    )

    it('selects a row whose job plans or is in review, and imports only the free folders', async () => {
        const wrapper = table([
            withJob('a', 'hashing'),
            withJob('b', 'ready'),
            row('c', 'Free'),
        ])
        await wrapper.get('[data-test=select-matching]').trigger('click')
        await wrapper.get('[data-test=import-selected]').trigger('click')
        await wrapper.get('[data-test=import-all]').trigger('click')
        expect(wrapper.emitted('import')).toEqual([[['c']], [['c']]])
    })

    it.each<[string, JobState[], string[]]>([
        ['review-selected', ['ready', 'hashing', 'failed'], ['a', 'c']],
        ['cancel-selected', ['importing', 'queued', 'imported'], ['b']],
    ])('%s sends the selected jobs it applies to', async (test, states, ids) => {
        const rows = states.map((state, index) => withJob('abc'.charAt(index), state))
        const wrapper = table(rows)
        await wrapper.get('[data-test=select-matching]').trigger('click')
        await wrapper.get(`[data-test=${test}]`).trigger('click')
        const event = test === 'review-selected' ? 'review' : 'cancel'
        const sent = wrapper.emitted<[TableRow[]]>(event)?.[0]?.[0] ?? []
        expect(sent.map(sentRow => sentRow.id)).toEqual(ids)
    })

    it.each<[string, JobState, string]>([
        ['cancel-all', 'ready', 'cancelAll'],
        ['clear-finished', 'cancelled', 'clear'],
    ])('%s acts once a job allows it', async (test, state, event) => {
        const wrapper = table([withJob('a', state)])
        await wrapper.get(`[data-test=${test}]`).trigger('click')
        expect(wrapper.emitted(event)).toEqual([[]])
    })

    it('opens the detail of a row whose job plans on a click on its name', async () => {
        const wrapper = table([withJob('a', 'hashing')])
        await wrapper.get('[data-test=name-a]').trigger('click')
        expect(wrapper.emitted('open')).toEqual([['a']])
    })

    it("moves the focus between the toolbar's enabled buttons with the arrow keys", async () => {
        const wrapper = table(ROWS, true)
        await wrapper.get('[data-test=select-a]').trigger('click')
        const first = wrapper.get<HTMLButtonElement>('[data-test=import-selected]')
        first.element.focus()
        await first.trigger('keydown', { key: 'ArrowRight' })
        await nextTick()
        const next = focusedTest()
        await wrapper
            .get('[data-test=import-all]')
            .trigger('keydown', { key: 'ArrowLeft' })
        await nextTick()
        expect([next, focusedTest()]).toEqual(['import-all', 'import-selected'])
        wrapper.unmount()
    })

    it('marks the first importable row current on the j key', async () => {
        const wrapper = table(ROWS, true)
        await press('j')
        expect(wrapper.get('[data-test=row-a]').attributes('aria-current')).toBe('true')
        wrapper.unmount()
    })

    it('selects the current row on the x key', async () => {
        const wrapper = table(ROWS, true)
        await press('j')
        await press('x')
        expect(wrapper.get('[data-test=select-a]').attributes('aria-checked')).toBe(
            'true',
        )
        wrapper.unmount()
    })

    it('opens the detail of the current row of a job on Enter', async () => {
        const wrapper = table([withJob('a', 'ready')], true)
        await press('j')
        await press('Enter')
        expect(wrapper.emitted('open')).toEqual([['a']])
        wrapper.unmount()
    })

    it('takes a j typed into the filter as text', async () => {
        const wrapper = table(ROWS, true)
        const filter = wrapper.get('input[type=search]').element
        filter.dispatchEvent(new KeyboardEvent('keydown', { key: 'j', bubbles: true }))
        await nextTick()
        expect(wrapper.findAll('[aria-current]')).toHaveLength(0)
        wrapper.unmount()
    })

    it('shows six placeholder rows while the folders load', () => {
        const wrapper = mount(FolderTable, {
            props: { rows: [], loading: true },
        })
        expect(
            wrapper
                .findAll('tbody tr.frow')
                .map(placeholder => placeholder.find('.skeleton').exists()),
        ).toEqual(Array.from({ length: 6 }, () => true))
    })

    it('shows markup in a name as text', () => {
        const markup = table().get('[data-test=row-d]')
        expect([
            markup.find('.release-text img').exists(),
            markup.text().includes('<img src=x onerror=alert(1)>'),
        ]).toEqual([false, true])
    })

    it('leaves Escape in an open dialog to the dialog', async () => {
        const wrapper = mount(FolderTable, {
            props: { rows: [withJob('a', 'ready')], opened: 'a' },
            attachTo: document.body,
        })
        const dialog = document.createElement('div')
        dialog.setAttribute('role', 'alertdialog')
        const button = document.createElement('button')
        dialog.append(button)
        document.body.append(dialog)
        const escape = new KeyboardEvent('keydown', {
            key: 'Escape',
            bubbles: true,
            cancelable: true,
        })
        button.dispatchEvent(escape)
        await nextTick()
        expect([wrapper.emitted('close'), escape.defaultPrevented]).toEqual([
            undefined,
            false,
        ])
        dialog.remove()
        wrapper.unmount()
    })
})

describe('FolderTable reasons', () => {
    it('shows one formatted line per check that stops a row, its file in code', () => {
        const reason = table().get('[data-test=row-d] .release-reason')
        expect([
            reason.findAll('.reason-line').map(line => line.text()),
            reason.get('code').text(),
        ]).toEqual([['Audio decoding: 51 damaged frames in 01.flac'], '01.flac'])
    })

    it('shows why a job ended in its row', () => {
        const job = jobSummary(readyRelease('g'), {
            state: 'skipped',
            reason: {
                kind: 'duplicate_in_library',
                albums: [{ album_id: 7, artist: 'A', album: 'B', year: null }],
            },
        })
        const wrapper = table([row('g', 'Skipped', { job, reason: job.reason })])
        expect(wrapper.get('[data-test=row-g] .release-reason').text()).toBe(
            'beets skipped it as a duplicate: the library has A - B, album 7',
        )
    })

    it.each([
        ['dr', true],
        ['no such name', false],
    ])(
        'takes Shift+A with the filter %s only while a row matches: %s',
        async (text, taken) => {
            const wrapper = table(ROWS, true)
            await wrapper.get('input[type=search]').setValue(text)
            const event = new KeyboardEvent('keydown', { key: 'A', cancelable: true })
            globalThis.dispatchEvent(event)
            await nextTick()
            expect(event.defaultPrevented).toBe(taken)
            wrapper.unmount()
        },
    )

    it('disables the queue commands while one is sent, and says why', async () => {
        const wrapper = table()
        await wrapper.setProps({ busy: true })
        await wrapper.get('[data-test=import-all]').trigger('click')
        const tests = ['import-all', 'cancel-all', 'clear-finished']
        expect([
            tests.map(test => wrapper.get(`[data-test=${test}]`).attributes('disabled')),
            wrapper.get('[data-test=import-all-reason]').text(),
            wrapper.emitted('import'),
        ]).toEqual([['', '', ''], 'A command of the queue is being sent.', undefined])
    })
})
