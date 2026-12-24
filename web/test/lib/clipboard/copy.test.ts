import { afterEach, describe, expect, it, vi } from 'vitest'

import { copyText } from '../../../src/lib/clipboard/copy'

/** Records what `document.execCommand('copy')` would copy: the selected text. */
function selectionCopier(copied: string[]): void {
    Object.defineProperty(document, 'execCommand', {
        configurable: true,
        value: (command: string) => {
            const area = document.activeElement
            if (command === 'copy' && area instanceof HTMLTextAreaElement) {
                copied.push(area.value)
                return true
            }
            return false
        },
    })
}

describe('copyText', () => {
    afterEach(() => {
        vi.unstubAllGlobals()
    })

    it('writes the text through the Clipboard API in a secure context', async () => {
        const writeText = vi.fn(async () => {})
        vi.stubGlobal('isSecureContext', true)
        vi.stubGlobal('navigator', { clipboard: { writeText } })
        expect([await copyText('rel-1'), writeText.mock.calls]).toEqual([
            true,
            [['rel-1']],
        ])
    })

    it.each([
        ['outside a secure context', false, undefined],
        [
            'when the Clipboard API refuses',
            true,
            {
                writeText: async () => {
                    throw new Error('refused')
                },
            },
        ],
    ])(
        'copies a selected text area %s, and leaves no text area',
        async (_name, secure, clipboard) => {
            const copied: string[] = []
            selectionCopier(copied)
            vi.stubGlobal('isSecureContext', secure)
            vi.stubGlobal('navigator', clipboard === undefined ? {} : { clipboard })
            expect([
                await copyText('rel-2'),
                copied,
                document.querySelectorAll('textarea').length,
            ]).toEqual([true, ['rel-2'], 0])
        },
    )
})
