import { describe, expect, it } from 'vitest'

// The built-in theme, which the server serves as the stylesheet of the default theme.
import defaultTheme from '../../../../src/beets_manager/interfaces/web/appearance/default.toml?raw'
import {
    CONTRAST_PAIRS,
    contrastRatio,
    keyHintRules,
    parseOklch,
    themeTables,
} from '../../../src/lib/theme/contrast'
import base from '../../../src/styles/base.css?raw'
import look from '../../../src/styles/look.css?raw'

import type { Oklch, TokenBlock } from '../../../src/lib/theme/contrast'

const BLOCKS = themeTables(defaultTheme)

function token(block: TokenBlock, name: string): Oklch {
    const value = block.tokens.get(name)
    if (!value) {
        throw new Error(`default ${block.appearance} has no --${name}`)
    }
    return value
}

const reference = BLOCKS.find(block => block.appearance === 'dark')

describe('contrast', () => {
    it('gives white on black 21:1', () => {
        expect(contrastRatio(parseOklch('1 0 0'), parseOklch('0 0 0'))).toBeCloseTo(21, 2)
    })

    it('reads the default theme in both appearances', () => {
        expect(BLOCKS.map(block => block.appearance).sort()).toEqual(['dark', 'light'])
    })

    it.each(BLOCKS)('default $appearance defines every token', block => {
        expect([...block.tokens.keys()].sort()).toEqual(
            [...(reference?.tokens.keys() ?? [])].sort(),
        )
    })

    it.each(
        BLOCKS.flatMap(block =>
            CONTRAST_PAIRS.map(([fg, bg, min]) => ({
                appearance: block.appearance,
                fg,
                bg,
                min,
                block,
            })),
        ),
    )('default $appearance: $fg on $bg', ({ block, fg, bg, min }) => {
        expect(contrastRatio(token(block, fg), token(block, bg))).toBeGreaterThanOrEqual(
            min,
        )
    })
})

const STYLESHEETS = { base, look }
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
            'look',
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
