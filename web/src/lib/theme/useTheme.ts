import type { ComputedRef, Ref } from 'vue'

import { computed, onScopeDispose, ref, watchEffect } from 'vue'

import { APPEARANCE_KEY, DEFAULT_THEME, resolveScheme, storedScheme } from './appearance'

import type { AppearanceView } from '../../api/generated/types.gen'
import type { ColorScheme, DarkPreference } from './appearance'

/**
 * Sets the theme and colour scheme on `root` from config.toml, this browser's stored
 * choice, and the system preference; `toggle` stores the opposite scheme in this browser.
 */
export function useTheme(
    config: Readonly<Ref<AppearanceView | undefined>>,
    preference: DarkPreference,
    storage: Pick<Storage, 'getItem' | 'setItem'>,
    root: HTMLElement,
): { scheme: ComputedRef<ColorScheme>; toggle: () => void } {
    const override = ref(storedScheme(storage))
    const prefersDark = ref(preference.dark)
    const unwatch = preference.watch(dark => {
        prefersDark.value = dark
    })
    onScopeDispose(unwatch)

    const scheme = computed(() =>
        resolveScheme(
            config.value?.appearance ?? 'system_default',
            override.value,
            prefersDark.value,
        ),
    )
    watchEffect(() => {
        root.dataset.theme = config.value?.theme ?? DEFAULT_THEME
        root.dataset.appearance = scheme.value
    })

    function toggle(): void {
        const next: ColorScheme = scheme.value === 'dark' ? 'light' : 'dark'
        storage.setItem(APPEARANCE_KEY, next)
        override.value = next
    }

    return { scheme, toggle }
}
