import type { Ref } from 'vue'

import { computed, onScopeDispose, ref, watch, watchEffect } from 'vue'

import { resolveScheme } from './appearance'

import type { Appearance } from '../../queries/appearance'
import type { DarkPreference } from './appearance'

/** The path of the applied theme's stylesheet, below the page's base URL. */
export const THEME_SHEET = 'api/appearance/theme.css'

/**
 * Sets `data-appearance` on `root` from the mode and the system preference, and
 * points `sheet` at the stylesheet again each time its entity tag changes.
 */
export function useTheme(
    appearance: Readonly<Ref<Appearance | undefined>>,
    preference: DarkPreference,
    root: HTMLElement,
    sheet: HTMLLinkElement | null,
): void {
    const prefersDark = ref(preference.dark)
    const unwatch = preference.watch(dark => {
        prefersDark.value = dark
    })
    onScopeDispose(unwatch)

    const scheme = computed(() =>
        resolveScheme(appearance.value?.view.mode ?? 'system', prefersDark.value),
    )
    watchEffect(() => {
        root.dataset.appearance = scheme.value
    })
    watch(
        () => appearance.value?.sheetTag ?? null,
        (tag, loaded) => {
            if (sheet && tag !== null && loaded !== null && tag !== loaded) {
                sheet.href = `${THEME_SHEET}?tag=${encodeURIComponent(tag)}`
            }
        },
    )
}
