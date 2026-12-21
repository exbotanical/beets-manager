import { describe, expect, it } from 'vitest'

import {
    CONTRAST_PAIRS,
    contrastRatio,
    keyHintRules,
    parseOklch,
    tokenBlocks,
} from '../../../src/lib/theme/contrast'
import base from '../../../src/styles/base.css?raw'
import instrumentPanel from '../../../src/styles/themes/instrument-panel.css?raw'
import linerNotes from '../../../src/styles/themes/liner-notes.css?raw'
import studio from '../../../src/styles/themes/studio.css?raw'
import tokens from '../../../src/styles/tokens.css?raw'

import type { Oklch, TokenBlock } from '../../../src/lib/theme/contrast'

const BLOCKS = tokenBlocks(tokens)

function token(block: TokenBlock, name: string): Oklch {
    const value = block.tokens.get(name)
    if (!value) {
        throw new Error(`${block.theme} ${block.appearance} has no --${name}`)
    }
    return value
}

const reference = BLOCKS.find(
    block => block.theme === 'studio' && block.appearance === 'dark',
)

describe('contrast', () => {
    it('gives white on black 21:1', () => {
        expect(contrastRatio(parseOklch('1 0 0'), parseOklch('0 0 0'))).toBeCloseTo(21, 2)
    })

    it('reads every theme in both appearances', () => {
        expect(BLOCKS.map(block => `${block.theme} ${block.appearance}`).sort()).toEqual([
            'instrument_panel dark',
            'instrument_panel light',
            'liner_notes dark',
            'liner_notes light',
            'studio dark',
            'studio light',
        ])
    })

    it.each(BLOCKS)('$theme $appearance defines every token', block => {
        expect([...block.tokens.keys()].sort()).toEqual(
            [...(reference?.tokens.keys() ?? [])].sort(),
        )
    })

    it.each(
        BLOCKS.flatMap(block =>
            CONTRAST_PAIRS.map(([fg, bg, min]) => ({
                theme: block.theme,
                appearance: block.appearance,
                fg,
                bg,
                min,
                block,
            })),
        ),
    )('$theme $appearance: $fg on $bg', ({ block, fg, bg, min }) => {
        expect(contrastRatio(token(block, fg), token(block, bg))).toBeGreaterThanOrEqual(
            min,
        )
    })
})

const STYLESHEETS = { base, instrumentPanel, linerNotes, studio }
// The tokens whose contrast a pair above checks, as foreground or background: an
// inverted button draws its key hints in its background colour.
const CHECKED = new Set(CONTRAST_PAIRS.flatMap(([fg, bg]) => [fg, bg]))
const TOKEN_COLOR = /^var\(--([\w-]+)\)$/

describe('key hints', () => {
    const rules = Object.entries(STYLESHEETS).flatMap(([sheet, css]) =>
        keyHintRules(css).map(rule => ({ sheet, rule, selector: rule.selector })),
    )

    it('are styled in every stylesheet that themes them', () => {
        expect([...new Set(rules.map(({ sheet }) => sheet))].sort()).toEqual([
            'base',
            'instrumentPanel',
            'linerNotes',
            'studio',
        ])
    })

    // A key hint inside a button is text: an opacity or an unchecked colour would
    // lower its contrast below what the token pairs check.
    it.each(rules)(
        '$sheet $selector keeps a checked colour at full opacity',
        ({ rule }) => {
            const color = rule.declarations.get('color')
            const token =
                color === undefined ? null : (TOKEN_COLOR.exec(color)?.[1] ?? color)
            expect({
                opacity: rule.declarations.get('opacity') ?? null,
                checked: token === null || CHECKED.has(token),
            }).toEqual({ opacity: null, checked: true })
        },
    )
})
