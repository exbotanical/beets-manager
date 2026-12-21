import { describe, expect, it } from 'vitest'

import {
    COLLAPSED_KEY,
    fieldSource,
    sectionIds,
    setCount,
    unsavedCount,
    useSectionState,
} from '../../../src/components/settings/sections'
import { editKey } from '../../../src/queries/settings'
import { memoryStorage } from '../../support/settings'

import type { SettingsEdit, TomlValue } from '../../../src/api/generated/types.gen'
import type { SchemaNode } from '../../../src/queries/settings'

const SHARE: SchemaNode = {
    kind: 'object',
    descriptions: {},
    properties: [
        [
            'targets',
            {
                kind: 'map',
                value: {
                    kind: 'object',
                    descriptions: {},
                    properties: [
                        ['root', { kind: 'string' }],
                        [
                            'device',
                            {
                                kind: 'nullable',
                                inner: {
                                    kind: 'object',
                                    descriptions: {},
                                    properties: [['model', { kind: 'string' }]],
                                },
                            },
                        ],
                    ],
                },
            },
        ],
    ],
}

function edits(...paths: string[][]): ReadonlyMap<string, SettingsEdit> {
    return new Map(paths.map(path => [editKey(path), { path, value: 'x' }]))
}

describe('useSectionState', () => {
    it('opens every section of a browser that collapsed none', () => {
        expect(useSectionState(memoryStorage()).isOpen('web')).toBe(true)
    })

    it('keeps a collapsed section collapsed in the next load', () => {
        const storage = memoryStorage()
        useSectionState(storage).setOpen('web', false)
        const next = useSectionState(storage)
        expect([next.isOpen('web'), next.isOpen('paths')]).toEqual([false, true])
    })

    it('expands a collapsed section again', () => {
        const storage = memoryStorage()
        const state = useSectionState(storage)
        state.setOpen('web', false)
        state.setOpen('web', true)
        expect(useSectionState(storage).isOpen('web')).toBe(true)
    })

    it.each([true, false])('sets every section open %s at once', open => {
        const storage = memoryStorage({ [COLLAPSED_KEY]: '["paths"]' })
        useSectionState(storage).setAll(['web', 'paths'], open)
        const next = useSectionState(storage)
        expect([next.isOpen('web'), next.isOpen('paths')]).toEqual([open, open])
    })

    it.each(['not json', '{"web": true}', '[1, "web"]'])(
        'reads the stored value %s without failing',
        stored => {
            const state = useSectionState(memoryStorage({ [COLLAPSED_KEY]: stored }))
            expect(state.isOpen('paths')).toBe(true)
        },
    )
})

describe('setCount', () => {
    it.each([
        ['no table', undefined, 0],
        ['a value', 3, 1],
        ['a list', ['a', 'b'], 1],
        ['an empty table', {}, 0],
        ['nested tables', { a: 1, b: { c: 'x', d: ['y'] } }, 3],
    ] satisfies [string, TomlValue | undefined, number][])(
        'counts %s as %i',
        (_name, user, count) => {
            expect(setCount(user)).toBe(count)
        },
    )
})

describe('unsavedCount', () => {
    it.each([
        ['the table', ['web'], 2],
        ['a key of it', ['web', 'port'], 1],
        ['another table', ['paths'], 0],
    ])('counts the edits within %s', (_name, path, count) => {
        expect(
            unsavedCount(edits(['web', 'port'], ['web', 'theme'], ['webs']), path),
        ).toBe(count)
    })
})

describe('fieldSource', () => {
    it.each([
        ['default', undefined, undefined],
        ['config', undefined, 'x'],
        ['edited', { path: ['k'], value: 'y' }, 'x'],
        ['removed', { path: ['k'], value: null }, 'x'],
    ] satisfies [string, SettingsEdit | undefined, TomlValue | undefined][])(
        'reads %s',
        (source, edit, user) => {
            expect(fieldSource(edit, user)).toBe(source)
        },
    )
})

describe('sectionIds', () => {
    it('lists each table, each named entry, and each optional table', () => {
        expect(
            sectionIds(['share'], SHARE, { targets: { soulseek: { root: '/s' } } }),
        ).toEqual([
            'share',
            'share.targets',
            'share.targets.soulseek',
            'share.targets.soulseek.device',
        ])
    })
})
