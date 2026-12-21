import { describe, expect, it } from 'vitest'

import { shortcutOf } from '../../../src/lib/keys/shortcuts'

import type { Shortcut } from '../../../src/lib/keys/shortcuts'

function press(key: string, fields: Partial<KeyboardEvent> = {}): null | Shortcut {
    return shortcutOf({
        key,
        altKey: false,
        ctrlKey: false,
        metaKey: false,
        target: null,
        ...fields,
    })
}

function input(type: string): HTMLInputElement {
    const element = document.createElement('input')
    element.type = type
    return element
}

function inDialog(role = 'alertdialog', sheet = false): HTMLButtonElement {
    const dialog = document.createElement('div')
    dialog.setAttribute('role', role)
    if (sheet) {
        dialog.dataset.sheet = ''
    }
    const button = document.createElement('button')
    dialog.append(button)
    return button
}

describe('shortcutOf', () => {
    it.each<[string, Shortcut]>([
        ['/', 'filter'],
        ['j', 'next'],
        ['k', 'previous'],
        ['x', 'toggle-select'],
        ['X', 'select-range'],
        ['Enter', 'open'],
        ['Escape', 'close'],
        ['A', 'select-matching'],
        ['i', 'import-selected'],
        ['I', 'import-all'],
        ['D', 'toggle-appearance'],
    ])('%s is %s', (key, shortcut) => {
        expect(press(key)).toBe(shortcut)
    })

    it.each<[string, Partial<KeyboardEvent>, null | Shortcut]>([
        ['j', { ctrlKey: true }, null],
        ['j', { target: input('text') }, null],
        ['x', { target: input('checkbox') }, 'toggle-select'],
        ['q', {}, null],
        ['Escape', { target: inDialog() }, null],
        ['j', { target: inDialog('dialog') }, null],
        ['j', { target: inDialog('dialog', true) }, 'next'],
        ['Escape', { target: inDialog('dialog', true) }, 'close'],
    ])('%s with %o is %s', (key, fields, shortcut) => {
        expect(press(key, fields)).toBe(shortcut)
    })
})
