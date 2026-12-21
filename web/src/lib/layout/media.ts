import type { Ref } from 'vue'

import { onScopeDispose, readonly, ref } from 'vue'

/** The widest viewport, in CSS pixels, on which the detail pane is a sheet over the table. */
export const SHEET_MAX_WIDTH = 1100

/** Returns whether the viewport matches `query`, kept current as the viewport changes. */
export function useMediaQuery(query: string): Readonly<Ref<boolean>> {
    const list = globalThis.matchMedia(query)
    const matches = ref(list.matches)
    const changed = (event: MediaQueryListEvent): void => {
        matches.value = event.matches
    }
    list.addEventListener('change', changed)
    onScopeDispose(() => {
        list.removeEventListener('change', changed)
    })
    return readonly(matches)
}
