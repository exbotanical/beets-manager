import type { VueWrapper } from '@vue/test-utils'

import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, describe, expect, it } from 'vitest'
import { defineComponent, h } from 'vue'

import { configureClient } from '../../src/api/client'
import { client } from '../../src/api/generated/client.gen'
import { useAppearance } from '../../src/queries/appearance'
import { isRecord } from '../../src/queries/settings'
import SettingsView from '../../src/views/SettingsView.vue'

import type {
    AppearanceView,
    SettingsView as Settings,
    SettingsRefused,
} from '../../src/api/generated/types.gen'

const JSON_HEADERS = { 'content-type': 'application/json' }
const SETTINGS: Settings = {
    schema: {
        type: 'object',
        properties: { logging: { $ref: '#/$defs/LoggingSettings' } },
        $defs: {
            Level: {
                type: 'string',
                enum: ['INFO', 'WARNING', 'ERROR'],
            },
            LoggingSettings: {
                type: 'object',
                properties: { level: { $ref: '#/$defs/Level' } },
            },
        },
    },
    effective: { logging: { level: 'INFO' } },
    user: {},
}
// A share target with an optional device, beside the logging table.
const SHARING: Settings = {
    schema: {
        type: 'object',
        properties: {
            share: { $ref: '#/$defs/Sharing' },
            logging: { $ref: '#/$defs/LoggingSettings' },
        },
        $defs: {
            ...(isRecord(SETTINGS.schema.$defs) ? SETTINGS.schema.$defs : {}),
            Sharing: {
                type: 'object',
                properties: {
                    targets: {
                        type: 'object',
                        additionalProperties: { $ref: '#/$defs/ShareTarget' },
                    },
                },
            },
            ShareTarget: {
                type: 'object',
                properties: {
                    root: { type: 'string' },
                    device: { anyOf: [{ $ref: '#/$defs/Device' }, { type: 'null' }] },
                },
            },
            Device: {
                type: 'object',
                properties: { model: { type: 'string' }, path: { type: 'string' } },
            },
        },
    },
    effective: {
        share: { targets: { soulseek: { root: '/s' } } },
        logging: { level: 'INFO' },
    },
    user: { share: { targets: { soulseek: { root: '/s' } } } },
}
// The vocabulary table, whose section offers to add the library's genres.
const VOCABULARY: Settings = {
    schema: {
        type: 'object',
        properties: { vocabulary: { $ref: '#/$defs/Vocabulary' } },
        $defs: {
            Vocabulary: {
                type: 'object',
                properties: {
                    known_genres: { type: 'array', items: { type: 'string' } },
                },
            },
        },
    },
    effective: { vocabulary: { known_genres: [] } },
    user: {},
}
const APPEARANCE: AppearanceView = {
    theme: 'default',
    mode: 'system',
    themes: [
        {
            id: 'default',
            name: 'Default',
            appearances: ['light', 'dark'],
            valid: true,
            error: null,
            warnings: [],
        },
    ],
}

const REFUSED: SettingsRefused = {
    detail: 'config.toml: logging.level: input should be INFO',
    problems: [{ path: ['logging', 'level'], message: 'Input should be INFO' }],
}

/** Answers the settings and appearance GETs and the settings PUT; records each request. */
function serving(
    settings: Settings = SETTINGS,
    refused: null | SettingsRefused = null,
): string[] {
    const requests: string[] = []
    configureClient()
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
            const request = input instanceof Request ? input : new Request(input, init)
            const { pathname } = new URL(request.url)
            const body = request.method === 'PUT' ? ` ${await request.text()}` : ''
            requests.push(`${request.method} ${pathname}${body}`)
            const answer =
                request.method === 'PUT'
                    ? (refused ?? { restart: false })
                    : pathname === '/api/appearance'
                      ? APPEARANCE
                      : settings
            const status = request.method === 'PUT' && refused ? 422 : 200
            return new Response(JSON.stringify(answer), { status, headers: JSON_HEADERS })
        },
    })
    return requests
}

function settingsPage() {
    return h(SettingsView)
}

// The page's shell, which keeps the appearance query active as App does.
const Shell = defineComponent({
    setup() {
        useAppearance()
        return settingsPage
    },
})

// The ID and the input value of each setting row of the page.
function rows(wrapper: VueWrapper): [string, string][] {
    return wrapper
        .findAll('.setting')
        .map(row => [
            row.attributes('data-test') ?? '',
            row.find<HTMLInputElement>('input').exists()
                ? row.get<HTMLInputElement>('input').element.value
                : '',
        ])
}

describe('SettingsView', () => {
    afterEach(() => {
        client.interceptors.error.clear()
    })

    it('shows a refused save in the save bar, at its field, and on its section', async () => {
        serving(SETTINGS, REFUSED)
        const wrapper = mount(Shell, {
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        await wrapper.get('[id="logging.level"]').setValue('WARNING')
        await wrapper.get('form').trigger('submit')
        await flushPromises()
        const refused = [
            wrapper.get('.savebar [role=alert]').text(),
            wrapper.get('[data-test="setting-logging.level"] .setting-errors').text(),
            wrapper.get('[data-test=section-logging] [data-test=section-errors]').text(),
        ]
        const discard = wrapper
            .findAll('.savebar button')
            .find(button => button.text() === 'Discard')
        await discard?.trigger('click')
        expect([refused, wrapper.find('.setting-errors').exists()]).toEqual([
            [REFUSED.detail, 'Input should be INFO', '1 error'],
            false,
        ])
        wrapper.unmount()
    })

    it('saves a setting and fetches the appearance again', async () => {
        const requests = serving()
        const wrapper = mount(Shell, {
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        await wrapper.get('[id="logging.level"]').setValue('WARNING')
        await wrapper.get('form').trigger('submit')
        await flushPromises()
        const put = requests.findIndex(request => request.startsWith('PUT'))
        expect([
            requests[put],
            requests.slice(put + 1).includes('GET /api/appearance'),
        ]).toEqual([
            'PUT /api/settings {"edits":[{"path":["logging","level"],"value":"WARNING"}]}',
            true,
        ])
        wrapper.unmount()
    })

    it('restores the loaded settings on Discard after an added table and key', async () => {
        serving(SHARING)
        const wrapper = mount(Shell, {
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        const before = rows(wrapper)
        const added = wrapper
            .findAll('button')
            .find(button => button.text() === 'Add device')
        await added?.trigger('click')
        await wrapper
            .get('[id="share.targets.soulseek.device.model"]')
            .setValue('FiiO_M21')
        await wrapper.get('[aria-label="New key of Share targets"]').setValue('m21')
        const add = wrapper.findAll('button').find(button => button.text() === 'Add')
        await add?.trigger('click')
        const edited = rows(wrapper).length
        const discard = wrapper
            .findAll('.savebar button')
            .find(button => button.text() === 'Discard')
        await discard?.trigger('click')
        expect([edited, rows(wrapper), wrapper.get('.savebar-count').text()]).toEqual([
            before.length + 3,
            before,
            'No unsaved changes',
        ])
        wrapper.unmount()
    })

    it('drops an added key without a value once a save succeeds', async () => {
        const requests = serving(SHARING)
        const wrapper = mount(Shell, {
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        await wrapper.get('[aria-label="New key of Share targets"]').setValue('m21')
        const add = wrapper.findAll('button').find(button => button.text() === 'Add')
        await add?.trigger('click')
        const added = wrapper.find('[id="share.targets.m21.root"]').exists()
        await wrapper.get('[id="logging.level"]').setValue('WARNING')
        await wrapper.get('form').trigger('submit')
        await flushPromises()
        expect([
            added,
            wrapper.find('[id="share.targets.m21.root"]').exists(),
            requests.filter(request => request.startsWith('PUT')),
        ]).toEqual([
            true,
            false,
            [
                'PUT /api/settings {"edits":[{"path":["logging","level"],"value":"WARNING"}]}',
            ],
        ])
        wrapper.unmount()
    })

    it('counts an unsaved edit at its section and drops it on Discard', async () => {
        serving()
        const wrapper = mount(Shell, {
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        await wrapper.get('[id="logging.level"]').setValue('WARNING')
        const edited = [
            wrapper.get('[data-test=section-logging] .count-tag').text(),
            wrapper.get('.savebar-count').text(),
        ]
        const discard = wrapper
            .findAll('.savebar button')
            .find(button => button.text() === 'Discard')
        await discard?.trigger('click')
        expect([
            edited,
            wrapper.get('.savebar-count').text(),
            wrapper.get<HTMLSelectElement>('[id="logging.level"]').element.value,
        ]).toEqual([['1 unsaved', '1 unsaved change'], 'No unsaved changes', 'INFO'])
        wrapper.unmount()
    })

    it("shows why the library's genres could not be added to known genres", async () => {
        configureClient()
        client.setConfig({
            baseUrl: 'http://127.0.0.1:8338',
            fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
                const request =
                    input instanceof Request ? input : new Request(input, init)
                const refused = request.method === 'POST'
                const body = refused
                    ? { detail: 'config.toml cannot be written' }
                    : new URL(request.url).pathname === '/api/appearance'
                      ? APPEARANCE
                      : VOCABULARY
                return new Response(JSON.stringify(body), {
                    status: refused ? 422 : 200,
                    headers: JSON_HEADERS,
                })
            },
        })
        const wrapper = mount(Shell, {
            global: { plugins: [createPinia(), PiniaColada] },
        })
        await flushPromises()
        await wrapper.get('[data-test=known-genres]').trigger('click')
        await flushPromises()
        expect(wrapper.get('[data-test=known-genres-error]').text()).toBe(
            'config.toml cannot be written',
        )
        wrapper.unmount()
    })
})
