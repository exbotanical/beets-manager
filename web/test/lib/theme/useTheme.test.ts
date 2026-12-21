import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { defineComponent, nextTick, ref } from 'vue'

import { client } from '../../../src/api/generated/client.gen'
import { APPEARANCE_KEY } from '../../../src/lib/theme/appearance'
import { useTheme } from '../../../src/lib/theme/useTheme'

import type { AppearanceView } from '../../../src/api/generated/types.gen'
import type { DarkPreference } from '../../../src/lib/theme/appearance'

class FakePreference implements DarkPreference {
    dark: boolean
    private readonly listeners = new Set<(dark: boolean) => void>()

    constructor(dark: boolean) {
        this.dark = dark
    }

    watch(listener: (dark: boolean) => void): () => void {
        this.listeners.add(listener)
        return () => this.listeners.delete(listener)
    }

    change(dark: boolean): void {
        this.dark = dark
        for (const listener of this.listeners) {
            listener(dark)
        }
    }
}

class MapStorage {
    readonly items = new Map<string, string>()

    getItem(key: string): null | string {
        return this.items.get(key) ?? null
    }

    setItem(key: string, value: string): void {
        this.items.set(key, value)
    }
}

function nothing(): null {
    return null
}

function themed(
    config: AppearanceView | undefined,
    preference: FakePreference,
    storage = new MapStorage(),
) {
    const root = document.createElement('div')
    let theme: ReturnType<typeof useTheme> | undefined
    const wrapper = mount(
        defineComponent({
            setup() {
                theme = useTheme(ref(config), preference, storage, root)
                return nothing
            },
        }),
    )
    return {
        root,
        storage,
        toggle: async () => {
            if (!theme) {
                throw new Error('the theme was expected to be set up')
            }
            theme.toggle()
            await nextTick()
        },
        wrapper,
    }
}

function applied(root: HTMLElement): [string | undefined, string | undefined] {
    return [root.dataset.theme, root.dataset.appearance]
}

const LINER_NOTES: AppearanceView = { theme: 'liner_notes', appearance: 'system_default' }

describe('useTheme', () => {
    it('applies the configured theme in the system appearance', () => {
        const { root } = themed(LINER_NOTES, new FakePreference(true))
        expect(applied(root)).toEqual(['liner_notes', 'dark'])
    })

    it('follows a change of the system preference', async () => {
        const preference = new FakePreference(true)
        const { root } = themed(LINER_NOTES, preference)
        preference.change(false)
        await nextTick()
        expect(applied(root)).toEqual(['liner_notes', 'light'])
    })

    it('applies Studio before config.toml answers', () => {
        const { root } = themed(undefined, new FakePreference(false))
        expect(applied(root)).toEqual(['studio', 'light'])
    })

    it('keeps the stored scheme over the configured one and the system', async () => {
        const preference = new FakePreference(false)
        const storage = new MapStorage()
        storage.setItem(APPEARANCE_KEY, 'dark')
        const { root } = themed(
            { theme: 'studio', appearance: 'light' },
            preference,
            storage,
        )
        const before = applied(root)
        preference.change(true)
        preference.change(false)
        await nextTick()
        expect([before, applied(root)]).toEqual([
            ['studio', 'dark'],
            ['studio', 'dark'],
        ])
    })

    it('stores a toggle in the browser alone and sends no request', async () => {
        const requests: string[] = []
        client.setConfig({
            baseUrl: 'http://127.0.0.1:8338',
            fetch: async (input: RequestInfo | URL) => {
                requests.push(String(input))
                return new Response('{}')
            },
        })
        const { root, storage, toggle } = themed(LINER_NOTES, new FakePreference(true))
        await toggle()
        expect([storage.items.get(APPEARANCE_KEY), applied(root), requests]).toEqual([
            'light',
            ['liner_notes', 'light'],
            [],
        ])
    })
})
