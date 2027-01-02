import { PiniaColada } from '@pinia/colada'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, describe, expect, it } from 'vitest'

import { configureClient } from '../../../src/api/client'
import { client } from '../../../src/api/generated/client.gen'
import AppearancePicker from '../../../src/components/settings/AppearancePicker.vue'

import type { AppearanceView } from '../../../src/api/generated/types.gen'

const JSON_HEADERS = { 'content-type': 'application/json' }
const VIEW: AppearanceView = {
    theme: 'dracula',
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
        {
            id: 'broken',
            name: 'broken',
            appearances: [],
            valid: false,
            error: 'dark: missing bg',
            warnings: [],
        },
        {
            id: 'dracula',
            name: 'Dracula',
            appearances: ['dark'],
            valid: true,
            error: null,
            warnings: ['unknown token dark.tone_pending, ignored'],
        },
    ],
}

/** Answers the appearance, its stylesheet, and each PUT; records each request. */
function serving(refusal: null | string = null): string[] {
    const requests: string[] = []
    configureClient()
    client.setConfig({
        baseUrl: 'http://127.0.0.1:8338',
        fetch: async (input: RequestInfo | URL, init?: RequestInit) => {
            const request = input instanceof Request ? input : new Request(input, init)
            const { pathname } = new URL(request.url)
            const body = request.method === 'PUT' ? ` ${await request.text()}` : ''
            requests.push(`${request.method} ${pathname}${body}`)
            if (pathname.endsWith('.css')) {
                return new Response(':root {}', {
                    headers: { 'content-type': 'text/css', 'etag': '"a"' },
                })
            }
            const refused = request.method === 'PUT' && refusal !== null
            return new Response(JSON.stringify(refused ? { detail: refusal } : VIEW), {
                status: refused ? 422 : 200,
                headers: JSON_HEADERS,
            })
        },
    })
    return requests
}

async function picker() {
    const wrapper = mount(AppearancePicker, {
        global: { plugins: [createPinia(), PiniaColada] },
    })
    await flushPromises()
    return wrapper
}

describe('AppearancePicker', () => {
    afterEach(() => {
        client.interceptors.error.clear()
    })

    it('shows the mode, the applied theme, each invalid theme disabled with its reason, and each warning', async () => {
        serving()
        const wrapper = await picker()
        const options = wrapper.findAll<HTMLOptionElement>('#selection-theme option')
        expect([
            wrapper.get<HTMLSelectElement>('#selection-mode').element.value,
            wrapper.get<HTMLSelectElement>('#selection-theme').element.value,
            options.map(option => [option.text(), option.element.disabled]),
            wrapper.findAll('[data-test=theme-warnings] li').map(item => item.text()),
        ]).toEqual([
            'system',
            'dracula',
            [
                ['Default', false],
                ['broken (invalid: dark: missing bg)', true],
                ['Dracula', false],
            ],
            ['Dracula: unknown token dark.tone_pending, ignored'],
        ])
        wrapper.unmount()
    })

    it.each([
        ['#selection-mode', 'dark', '{"mode":"dark"}'],
        ['#selection-theme', 'default', '{"theme":"default"}'],
    ])(
        'saves a change of %s to %s at once and reads the appearance again',
        async (control, value, sent) => {
            const requests = serving()
            const wrapper = await picker()
            await wrapper.get(control).setValue(value)
            await flushPromises()
            const put = requests.findIndex(request => request.startsWith('PUT'))
            expect([requests[put], requests.slice(put + 1).sort()]).toEqual([
                `PUT /api/appearance ${sent}`,
                ['GET /api/appearance', 'GET /api/appearance/theme.css'],
            ])
            wrapper.unmount()
        },
    )

    it('shows why a selection was refused', async () => {
        serving('no theme has that ID')
        const wrapper = await picker()
        await wrapper.get('#selection-theme').setValue('default')
        await flushPromises()
        expect(wrapper.get('[data-test=appearance-error]').text()).toBe(
            'no theme has that ID',
        )
        wrapper.unmount()
    })
})
