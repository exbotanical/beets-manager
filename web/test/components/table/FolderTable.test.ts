import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { nextTick } from 'vue'

import FolderTable from '../../../src/components/table/FolderTable.vue'
import { jobView, readyRelease } from '../../support/views'

import type { JobState } from '../../../src/api/events'
import type { TableRow } from '../../../src/components/table/rows'

function row(id: string, name: string, fields: Partial<TableRow> = {}): TableRow {
    return {
        id,
        name,
        notUtf8: false,
        rawName: null,
        folderState: 'pending',
        reason: '',
        job: null,
        progress: null,
        ...fields,
    }
}

const ROWS: TableRow[] = [
    row('a', 'Drumming', { folderState: 'accepted' }),
    row('b', 'Different Trains'),
    row('c', 'Drone notes', { folderState: 'rejected', reason: 'it has no audio files' }),
    row('d', '<img src=x onerror=alert(1)>', {
        folderState: 'failed',
        reason: 'decode failed',
    }),
    row('e', 'Hosianna Mantra', { folderState: 'skipped', reason: 'cache damaged' }),
    row('f', 'Café', { notUtf8: true, rawName: String.raw`Caf\xe9` }),
]

function table(rows = ROWS, attached = false) {
    return mount(FolderTable, {
        props: { rows },
        ...(attached ? { attachTo: document.body } : {}),
    })
}

function withJob(id: string, state: JobState): TableRow {
    return row(id, `Release ${id}`, { job: jobView(readyRelease(id), { state }) })
}

async function press(key: string): Promise<void> {
    globalThis.dispatchEvent(new KeyboardEvent('keydown', { key }))
    await nextTick()
}

function shown(wrapper: ReturnType<typeof table>): (string | undefined)[] {
    return wrapper
        .findAll('tr')
        .map(tableRow => tableRow.attributes('data-test'))
        .filter(test => test?.startsWith('row-'))
}

describe('FolderTable', () => {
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
        ['import-selected', 'Select a folder that has no job in the queue to import it.'],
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
        expect(
            wrapper.get<HTMLInputElement>('[data-test=select-a]').element.checked,
        ).toBe(true)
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
