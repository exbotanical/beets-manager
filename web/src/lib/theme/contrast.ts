/** A colour in OKLCH: lightness 0–1, chroma, and hue in degrees. */
export interface Oklch {
    l: number
    c: number
    h: number
}

/** The colour tokens of one appearance of a theme, by CSS custom property name. */
export interface TokenBlock {
    appearance: string
    tokens: Map<string, Oklch>
}

type ContrastPair = readonly [fg: string, bg: string, min: number]

function textOn(fgs: string[], bgs: string[], min = 4.5): ContrastPair[] {
    return fgs.flatMap(fg => bgs.map((bg): ContrastPair => [fg, bg, min]))
}

const SURFACES = ['bg', 'surface', 'surface-2', 'surface-3']

/** Each foreground token, the background it is drawn on, and the WCAG minimum ratio. */
export const CONTRAST_PAIRS: readonly ContrastPair[] = [
    ...textOn(['text', 'text-2', 'text-3'], SURFACES),
    ...textOn(['accent-ink'], ['surface', 'surface-2', 'accent-weak']),
    ['accent-text', 'accent', 4.5],
    ...textOn(['ok'], ['surface', 'ok-weak']),
    ...textOn(['warn'], ['surface', 'warn-weak']),
    ...textOn(['danger'], ['surface', 'danger-weak']),
    ['add-ink', 'add-bg', 4.5],
    ['del-ink', 'del-bg', 4.5],
    ['chg-ink', 'chg-bg', 4.5],
    ...textOn(['focus'], ['bg', 'surface'], 3),
    ['meter-fill', 'meter-track', 3],
]

// A [light] or [dark] table of a theme file, up to the next table or the end.
const TABLE = /^\[(dark|light)\]$([\s\S]*?)(?=^\[|(?![\s\S]))/gm
const TOKEN = /^(\w+)\s*=\s*"oklch\(([^)]*)\)"$/gm

/** Reads the lightness, chroma, and hue of an `oklch()` argument; an alpha after `/` is ignored. */
export function parseOklch(value: string): Oklch {
    const [l = Number.NaN, c = Number.NaN, h = Number.NaN] = (value.split('/')[0] ?? '')
        .trim()
        .split(/\s+/)
        .map(Number)
    return { l, c, h }
}

/** Returns the WCAG 2 relative luminance of an OKLCH colour, clipped to sRGB. */
export function luminance({ l: L, c: C, h }: Oklch): number {
    const a = C * Math.cos((h * Math.PI) / 180)
    const b = C * Math.sin((h * Math.PI) / 180)
    const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3
    const [r = 0, g = 0, bl = 0] = [
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
    ].map(v => Math.min(1, Math.max(0, v)))
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl
}

export function contrastRatio(fg: Oklch, bg: Oklch): number {
    const [hi = 0, lo = 0] = [luminance(fg), luminance(bg)].sort((x, y) => y - x)
    return (hi + 0.05) / (lo + 0.05)
}

/**
 * Returns each appearance table of a theme file with its `oklch()` colours, each named
 * by its CSS custom property without the leading `--`.
 */
export function themeTables(toml: string): TokenBlock[] {
    return [...toml.matchAll(TABLE)].map(([, appearance = '', body = '']) => ({
        appearance,
        tokens: new Map(
            [...body.matchAll(TOKEN)].map(([, key = '', value = '']) => [
                key.replaceAll('_', '-'),
                parseOklch(value),
            ]),
        ),
    }))
}

/** A rule of a stylesheet that styles key hints: `kbd`, or their `.keys` group. */
export interface KeyHintRule {
    selector: string
    declarations: Map<string, string>
}

const COMMENT = /\/\*[\s\S]*?\*\//g
const KEY_HINT_RULE = /([^;{}]*(?:\bkbd\b|\.keys\b)[^;{}]*)\{([^{}]*)\}/g
const DECLARATION = /([\w-]+)\s*:\s*([^;]+)/g

/** Returns each rule of `css` whose selector names `kbd` or `.keys`, nested or not. */
export function keyHintRules(css: string): KeyHintRule[] {
    return [...css.replaceAll(COMMENT, '').matchAll(KEY_HINT_RULE)].map(
        ([, selector = '', body = '']) => ({
            selector: selector.trim().replaceAll(/\s+/g, ' '),
            declarations: new Map(
                [...body.matchAll(DECLARATION)].map(([, name = '', value = '']) => [
                    name,
                    value.trim(),
                ]),
            ),
        }),
    )
}
