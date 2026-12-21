import { shallowRef } from 'vue'

import { useSectionState } from '../../src/components/settings/sections'
import { editKey } from '../../src/queries/settings'

import type {
    EditValue,
    SettingProblemView,
    SettingsEdit,
} from '../../src/api/generated/types.gen'
import type { SettingsForm } from '../../src/components/settings/form'

/** A Storage that keeps its items in memory. */
export function memoryStorage(items: Record<string, string> = {}): Storage {
    const map = new Map(Object.entries(items))
    return {
        get length() {
            return map.size
        },
        clear: () => {
            map.clear()
        },
        getItem: key => map.get(key) ?? null,
        key: index => [...map.keys()][index] ?? null,
        removeItem: key => {
            map.delete(key)
        },
        setItem: (key, value) => {
            map.set(key, value)
        },
    }
}

/** A Settings form that records its edits as the Settings view does. */
export function settingsForm(
    storage: Storage = memoryStorage(),
    problems: readonly SettingProblemView[] = [],
): SettingsForm {
    const edits = shallowRef<ReadonlyMap<string, SettingsEdit>>(new Map())
    return {
        edits,
        problems: shallowRef(problems),
        sections: useSectionState(storage),
        change: (path: string[], value: EditValue | null) => {
            edits.value = new Map([...edits.value, [editKey(path), { path, value }]])
        },
        discard: (path: string[]) => {
            const own = editKey(path)
            const within = editKey([...path, ''])
            edits.value = new Map(
                [...edits.value].filter(
                    ([key]) => key !== own && !key.startsWith(within),
                ),
            )
        },
    }
}
