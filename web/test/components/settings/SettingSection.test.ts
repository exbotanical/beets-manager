import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { SETTINGS_FORM } from '../../../src/components/settings/form'
import SettingSection from '../../../src/components/settings/SettingSection.vue'
import { settingsForm } from '../../support/settings'

import type { TomlValue } from '../../../src/api/generated/types.gen'
import type { SettingsForm } from '../../../src/components/settings/form'
import type { SchemaNode } from '../../../src/queries/settings'

const DEVICE: SchemaNode = {
    kind: 'nullable',
    inner: {
        kind: 'object',
        descriptions: {},
        properties: [
            ['model', { kind: 'string' }],
            ['path', { kind: 'string' }],
        ],
    },
}
const NAMES: SchemaNode = { kind: 'map', value: { kind: 'string' } }

function section(
    node: SchemaNode,
    value: TomlValue | undefined,
    user: TomlValue | undefined,
    form: SettingsForm,
) {
    return mount(SettingSection, {
        props: {
            path: ['target', 'device'],
            schemaPath: ['target', 'device'],
            node,
            value,
            user,
            label: 'Device',
        },
        global: { provide: { [SETTINGS_FORM]: form } },
    })
}

function button(wrapper: ReturnType<typeof section>, text: string) {
    const found = wrapper.findAll('button').find(candidate => candidate.text() === text)
    if (!found) {
        throw new Error(`no button reads ${text}`)
    }
    return found
}

function settings(wrapper: ReturnType<typeof section>): (string | undefined)[] {
    return wrapper.findAll('.setting').map(row => row.attributes('data-test'))
}

function edits(form: SettingsForm): [string, unknown][] {
    return [...form.edits.value.values()].map(edit => [edit.path.join('.'), edit.value])
}

describe('SettingSection', () => {
    it('shows the settings of an added table and drops their edits on Remove', async () => {
        const form = settingsForm()
        const wrapper = section(DEVICE, undefined, undefined, form)
        const empty = settings(wrapper)
        await button(wrapper, 'Add device').trigger('click')
        const added = settings(wrapper)
        await wrapper.get('[id="target.device.model"]').setValue('FiiO_M21')
        const typed = edits(form)
        await button(wrapper, 'Remove device').trigger('click')
        expect([empty, added, typed, edits(form), settings(wrapper)]).toEqual([
            [],
            ['setting-target.device.model', 'setting-target.device.path'],
            [['target.device.model', 'FiiO_M21']],
            [],
            [],
        ])
    })

    it('removes a table that config.toml sets on Remove', async () => {
        const form = settingsForm()
        const device = { model: 'FiiO_M21', path: '/sdcard/Music' }
        const wrapper = section(DEVICE, device, device, form)
        await wrapper.get('[id="target.device.model"]').setValue('FiiO_M11')
        await button(wrapper, 'Remove device').trigger('click')
        expect(edits(form)).toEqual([['target.device', null]])
    })

    it('counts the errors within it and shows those that no field shows', () => {
        const form = settingsForm(undefined, [
            { path: ['target', 'device', 'model'], message: 'Field required' },
            { path: ['target', 'device', 'serial'], message: 'Extra inputs' },
            { path: ['target', 'links'], message: 'Input should be a link kind' },
        ])
        const device = { model: '', path: '/sdcard/Music' }
        const wrapper = section(DEVICE, device, device, form)
        expect([
            wrapper.get('[data-test=section-errors]').text(),
            wrapper.findAll('.section-errors li').map(item => item.text()),
            wrapper.findAll('.setting-errors li').map(item => item.text()),
        ]).toEqual(['2 errors', ['serial: Extra inputs'], ['Field required']])
    })

    it('shows every error of a table that is not set in its header', () => {
        const form = settingsForm(undefined, [
            { path: ['target', 'device', 'model'], message: 'Field required' },
        ])
        const wrapper = section(DEVICE, undefined, undefined, form)
        expect(wrapper.findAll('.section-errors li').map(item => item.text())).toEqual([
            'model: Field required',
        ])
    })

    it('adds a row for a new key of a table of named entries', async () => {
        const form = settingsForm()
        const wrapper = section(NAMES, { jazz: 'Jazz' }, { jazz: 'Jazz' }, form)
        await wrapper.get('input[placeholder="New key"]').setValue('rock')
        await button(wrapper, 'Add').trigger('click')
        expect(settings(wrapper)).toEqual([
            'setting-target.device.jazz',
            'setting-target.device.rock',
        ])
    })
})
