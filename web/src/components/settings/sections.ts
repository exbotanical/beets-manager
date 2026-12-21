import { ref } from 'vue'

import { childOf, editKey, isRecord } from '../../queries/settings'

import type { SettingsEdit, TomlValue } from '../../api/generated/types.gen'
import type { SchemaNode } from '../../queries/settings'

/** The local storage key of the Settings sections that are collapsed in this browser. */
export const COLLAPSED_KEY = 'beets-manager.settings-collapsed'

/** Which Settings sections are open; a section is open until it is collapsed. */
export interface SectionState {
    isOpen: (id: string) => boolean
    setOpen: (id: string, open: boolean) => void
    setAll: (ids: readonly string[], open: boolean) => void
}

type SectionStorage = Pick<Storage, 'getItem' | 'setItem'>

/** Returns the sections' state, which `storage` keeps across loads of the page. */
export function useSectionState(storage: SectionStorage): SectionState {
    const collapsed = ref<ReadonlySet<string>>(stored(storage))

    function save(next: ReadonlySet<string>): void {
        collapsed.value = next
        storage.setItem(COLLAPSED_KEY, JSON.stringify([...next]))
    }

    return {
        isOpen: id => !collapsed.value.has(id),
        setOpen: (id, open) => {
            const next = new Set(collapsed.value)
            if (open) {
                next.delete(id)
            } else {
                next.add(id)
            }
            save(next)
        },
        setAll: (ids, open) => {
            const next = new Set(collapsed.value)
            for (const id of ids) {
                if (open) {
                    next.delete(id)
                } else {
                    next.add(id)
                }
            }
            save(next)
        },
    }
}

/** Returns the ID of the section of the table at `path`. */
export function sectionId(path: readonly string[]): string {
    return path.join('.')
}

/** Returns whether a setting renders as a section of its own: a table of settings. */
export function isSection(node: SchemaNode): boolean {
    return node.kind === 'nullable'
        ? isSection(node.inner)
        : node.kind === 'object' || node.kind === 'map'
}

/** Returns the IDs of the section at `path` and of every section within it. */
export function sectionIds(
    path: readonly string[],
    node: SchemaNode,
    value: TomlValue | undefined,
): string[] {
    if (node.kind === 'nullable') {
        return sectionIds(path, node.inner, value)
    }
    if (node.kind === 'object') {
        return [
            sectionId(path),
            ...node.properties.flatMap(([key, child]) =>
                sectionIds([...path, key], child, childOf(value, key)),
            ),
        ]
    }
    if (node.kind !== 'map') {
        return []
    }
    const keys = isRecord(value) ? Object.keys(value) : []
    return [
        sectionId(path),
        ...keys.flatMap(key =>
            sectionIds([...path, key], node.value, childOf(value, key)),
        ),
    ]
}

/** Returns the count of values that config.toml sets within `user`. */
export function setCount(user: TomlValue | undefined): number {
    if (user === undefined) {
        return 0
    }
    if (!isRecord(user)) {
        return 1
    }
    return Object.keys(user).reduce(
        (count, key) => count + setCount(childOf(user, key)),
        0,
    )
}

/** Returns the count of the pending edits at `path` or within it. */
export function unsavedCount(
    edits: ReadonlyMap<string, SettingsEdit>,
    path: readonly string[],
): number {
    const own = editKey(path)
    const within = editKey([...path, ''])
    return [...edits.keys()].filter(key => key === own || key.startsWith(within)).length
}

function stored(storage: SectionStorage): ReadonlySet<string> {
    try {
        const value: unknown = JSON.parse(storage.getItem(COLLAPSED_KEY) ?? '[]')
        return new Set(
            Array.isArray(value)
                ? value.filter((id: unknown): id is string => typeof id === 'string')
                : [],
        )
    } catch (error) {
        if (error instanceof SyntaxError) {
            return new Set()
        }
        throw error
    }
}

/** Where a field's value comes from: the defaults, config.toml, or a pending edit. */
export type FieldSource = 'config' | 'default' | 'edited' | 'removed'

/** Returns a field's source, from its pending edit and the value config.toml sets. */
export function fieldSource(
    edit: SettingsEdit | undefined,
    user: TomlValue | undefined,
): FieldSource {
    if (edit !== undefined) {
        return edit.value === null ? 'removed' : 'edited'
    }
    return user === undefined ? 'default' : 'config'
}
