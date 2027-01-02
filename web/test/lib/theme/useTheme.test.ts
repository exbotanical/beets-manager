import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { defineComponent, nextTick, ref } from 'vue'

import { THEME_SHEET, useTheme } from '../../../src/lib/theme/useTheme'

import type { AppearanceMode } from '../../../src/api/generated/types.gen'
import type { DarkPreference } from '../../../src/lib/theme/appearance'
import type { Appearance } from '../../../src/queries/appearance'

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

function nothing(): null {
    return null
}

function appearance(mode: AppearanceMode, sheetTag: null | string = '"a"'): Appearance {
    return { view: { theme: 'default', mode, themes: [] }, sheetTag }
}

function themed(initial: Appearance | undefined, preference: FakePreference) {
    const root = document.createElement('div')
    const sheet = document.createElement('link')
    sheet.href = THEME_SHEET
    const state = ref(initial)
    const wrapper = mount(
        defineComponent({
            setup() {
                useTheme(state, preference, root, sheet)
                return nothing
            },
        }),
    )
    return { root, sheet, state, wrapper }
}

describe('useTheme', () => {
    it.each<[AppearanceMode | undefined, boolean, string]>([
        [undefined, true, 'dark'],
        ['system', false, 'light'],
        ['light', true, 'light'],
        ['dark', false, 'dark'],
    ])('applies the mode %s with a dark preference %s as %s', (mode, dark, scheme) => {
        const { root } = themed(
            mode === undefined ? undefined : appearance(mode),
            new FakePreference(dark),
        )
        expect(root.dataset.appearance).toBe(scheme)
    })

    it('follows a change of the system preference in the system mode', async () => {
        const preference = new FakePreference(true)
        const { root } = themed(appearance('system'), preference)
        preference.change(false)
        await nextTick()
        expect(root.dataset.appearance).toBe('light')
    })

    it('follows a change of the mode without a reload', async () => {
        const { root, state } = themed(appearance('light'), new FakePreference(false))
        state.value = appearance('dark')
        await nextTick()
        expect(root.dataset.appearance).toBe('dark')
    })

    it.each([
        { change: 'the first tag', tags: ['"a"'], href: THEME_SHEET },
        { change: 'an unchanged tag', tags: ['"a"', '"a"'], href: THEME_SHEET },
        { change: 'a missing tag', tags: ['"a"', null], href: THEME_SHEET },
        {
            change: 'a changed tag',
            tags: ['"a"', '"b"'],
            href: `${THEME_SHEET}?tag=%22b%22`,
        },
    ])(
        'loads the stylesheet again only on a changed tag: $change',
        async ({ tags, href }) => {
            const { sheet, state } = themed(undefined, new FakePreference(false))
            for (const tag of tags) {
                state.value = appearance('system', tag)
                await nextTick()
            }
            expect(sheet.getAttribute('href')).toBe(href)
        },
    )
})
