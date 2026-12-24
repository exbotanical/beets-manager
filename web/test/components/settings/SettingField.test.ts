import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { SETTINGS_FORM } from '../../../src/components/settings/form'
import SettingField from '../../../src/components/settings/SettingField.vue'
import { settingsForm } from '../../support/settings'

import type { TomlValue } from '../../../src/api/generated/types.gen'
import type { SettingsForm } from '../../../src/components/settings/form'
import type { SchemaNode } from '../../../src/queries/settings'

function field(
    node: SchemaNode,
    value: TomlValue | undefined,
    user: TomlValue | undefined = undefined,
    form: SettingsForm = settingsForm(),
) {
    return mount(SettingField, {
        props: {
            path: ['table', 'key'],
            node,
            value,
            user,
            label: 'Key',
            tomlKey: 'key',
        },
        global: { provide: { [SETTINGS_FORM]: form } },
    })
}

function edits(form: SettingsForm): unknown[] {
    return [...form.edits.value.values()].map(edit => edit.value)
}

// Each schema form, a value of it, and the selector of the control it renders.
const SHAPES: [string, SchemaNode, TomlValue | undefined, string][] = [
    ['boolean', { kind: 'boolean' }, true, '[role=switch]'],
    ['number', { kind: 'number', integer: true }, 3, 'input[type=number]'],
    ['string', { kind: 'string' }, 'x', 'input[type=text]'],
    ['enum', { kind: 'enum', options: ['idle', 'none'] }, 'idle', 'select'],
    ['list', { kind: 'list', numbers: false }, ['a'], '[data-test=list]'],
    ['list or path', { kind: 'listOrPath' }, ['a'], '[data-test=list-or-path]'],
    [
        'nullable',
        { kind: 'nullable', inner: { kind: 'string' } },
        undefined,
        'input[placeholder="Not set"]',
    ],
]

// The source of a value, and what the field shows and offers for it.
const SOURCES: [string, TomlValue | undefined, boolean, string, [string, boolean][]][] = [
    ['the default', undefined, false, 'Default', [['Reset', true]]],
    ['config.toml', 'x', false, 'In config.toml', [['Reset', false]]],
    ['an unsaved edit', 'x', true, 'Unsaved', [['Undo', false]]],
]

describe('SettingField', () => {
    it.each(SHAPES)(
        'renders a %s setting with its control',
        (_name, node, value, selector) => {
            expect(field(node, value).find(selector).exists()).toBe(true)
        },
    )

    it('shows the label once, beside the TOML key', () => {
        const wrapper = field({ kind: 'string' }, 'x')
        expect([
            wrapper.findAll('label.setting-label').map(label => label.text()),
            wrapper.get('.setting-key').text(),
        ]).toEqual([['Key'], 'key'])
    })

    it.each(SOURCES)(
        'shows a value from %s and its reset control',
        async (_name, user, edited, tag, buttons) => {
            const form = settingsForm()
            if (edited) {
                form.change(['table', 'key'], 'y')
            }
            const wrapper = field({ kind: 'string' }, 'x', user, form)
            await wrapper.vm.$nextTick()
            expect([
                wrapper.get('.source-tag').text(),
                wrapper
                    .findAll('button')
                    .map(button => [
                        button.text(),
                        button.attributes('disabled') !== undefined,
                    ]),
            ]).toEqual([tag, buttons])
        },
    )

    it('removes a value that config.toml sets on Reset', async () => {
        const form = settingsForm()
        await field({ kind: 'string' }, 'x', 'x', form).get('button').trigger('click')
        expect(edits(form)).toEqual([null])
    })

    it('drops the unsaved edit on Undo', async () => {
        const form = settingsForm()
        form.change(['table', 'key'], 'y')
        await field({ kind: 'string' }, 'y', 'x', form).get('button').trigger('click')
        expect(edits(form)).toEqual([])
    })

    it.each([
        ['string', { kind: 'string' }],
        ['number', { kind: 'number', integer: true }],
    ] satisfies [string, SchemaNode][])(
        'records a cleared nullable %s as a removal',
        async (_name, inner) => {
            const form = settingsForm()
            const wrapper = field({ kind: 'nullable', inner }, undefined, undefined, form)
            await wrapper.get('input').setValue('')
            expect(edits(form)).toEqual([null])
        },
    )

    it('shows each error at its field and marks the control invalid', () => {
        const form = settingsForm(undefined, [
            { path: ['table', 'key'], message: 'Input should be a valid integer' },
            { path: ['table', 'key', 0], message: 'Input should be positive' },
            { path: ['table', 'other'], message: 'Field required' },
        ])
        const wrapper = field({ kind: 'string' }, 'x', undefined, form)
        const input = wrapper.get('input')
        expect([
            wrapper.findAll('.setting-errors li').map(item => item.text()),
            input.attributes('aria-invalid'),
            wrapper.find(`[id="${input.attributes('aria-describedby') ?? ''}"]`).exists(),
        ]).toEqual([
            ['Input should be a valid integer', '0: Input should be positive'],
            'true',
            true,
        ])
    })

    it('marks a field without errors valid', () => {
        const wrapper = field({ kind: 'string' }, 'x')
        expect([
            wrapper.find('.setting-errors').exists(),
            wrapper.get('input').attributes('aria-invalid'),
        ]).toEqual([false, undefined])
    })

    it('records a list-or-path setting in path mode as a string', async () => {
        const form = settingsForm()
        const wrapper = field({ kind: 'listOrPath' }, ['Drone'], undefined, form)
        await wrapper.findAll('input[type=radio]')[1]?.setValue(true)
        await wrapper.get('input[type=text]').setValue('/home/u/genres.txt')
        expect(edits(form)).toEqual(['/home/u/genres.txt'])
    })
})
