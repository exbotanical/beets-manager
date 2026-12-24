import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { describe, expect, it } from 'vitest'

import { client } from '../../../src/api/generated/client.gen'
import FolderCard from '../../../src/components/release/FolderCard.vue'
import { tableRows } from '../../../src/components/table/rows'
import { component, folderDetail, folderRow } from '../../support/views'

import type { FolderDetail, FolderRow } from '../../../src/api/generated/types.gen'

const JSON_HEADERS = { 'content-type': 'application/json' }
const DECODE = component('decode', 'justify', {
    label: 'Audio decoding',
    outcome: 'fail',
    detail: '01.flac: 51 damaged frames',
})

const BLOCKED = 'Importing is unavailable while a run is in review.'

function card(row: FolderRow, detail: FolderDetail, blocked: null | string = null) {
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async () =>
            new Response(JSON.stringify(detail), { headers: JSON_HEADERS }),
    })
    const [tableRow] = tableRows([row], null, [])
    if (!tableRow) {
        throw new Error('a row was expected')
    }
    return mount(FolderCard, {
        props: { row: tableRow, blocked },
        global: { plugins: [createPinia(), PiniaColada] },
    })
}

describe('FolderCard', () => {
    it('shows a failed folder with its cached failing check and its files', async () => {
        const row = folderRow('a', { state: 'failed', reason: 'decode failed' })
        const wrapper = card(
            row,
            folderDetail('a', { state: 'failed', cached: true, components: [DECODE] }),
        )
        await flushPromises()
        expect([
            wrapper.get('[data-check=decode]').attributes('data-status'),
            wrapper.get('[data-test=folder-reason]').text(),
            wrapper.get('[data-test=files]').text(),
            wrapper.get('[data-test=import-folder]').attributes('disabled'),
        ]).toEqual([
            'fail',
            'decode failed',
            expect.stringContaining('01.flac'),
            undefined,
        ])
    })

    it.each([
        [
            'pending',
            'pending',
            true,
            'No check has a cached result yet; an import runs them.',
        ],
        ['rejected', 'rejected', false, 'The folder has no plan.'],
        ['skipped', 'skipped', false, 'The folder has no plan.'],
    ] as const)(
        'says that a %s folder has no cached plan',
        async (_name, state, offered, text) => {
            const components =
                state === 'pending'
                    ? [component('decode', 'none', { outcome: 'not_run' })]
                    : []
            const wrapper = card(
                folderRow('a', { state }),
                folderDetail('a', { state, components }),
            )
            await flushPromises()
            expect([
                wrapper.get('[data-test=no-cached-plan]').text(),
                wrapper.get('[data-test=import-folder]').attributes('disabled') ===
                    undefined,
            ]).toEqual([text, offered])
        },
    )

    it('disables the import while a run is active and says why', async () => {
        const wrapper = card(folderRow('a'), folderDetail('a'), BLOCKED)
        const button = wrapper.get('[data-test=import-folder]')
        expect([
            button.attributes('disabled'),
            button.attributes('aria-describedby'),
            wrapper.get('#folder-import-blocked').text(),
        ]).toEqual(['', 'folder-import-blocked', BLOCKED])
    })

    it('asks the page to import the folder', async () => {
        const wrapper = card(folderRow('a'), folderDetail('a'))
        await wrapper.get('[data-test=import-folder]').trigger('click')
        expect(wrapper.emitted('import')).toEqual([['a']])
    })
})
