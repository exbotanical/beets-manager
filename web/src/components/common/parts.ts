/** Whether a value meets the bound that it is judged by. */
export type Tone = 'bad' | 'good'

/** A run of formatted text: plain, a file or ID in code style, a number, or a badge. */
export type Part =
    | { kind: 'badge'; text: string; tone: Tone }
    | { kind: 'code'; text: string }
    | { kind: 'num'; text: string }
    | { kind: 'text'; text: string }

/** Returns the text of `parts`, as a tooltip or a screen reader reads it. */
export function plainText(parts: readonly Part[]): string {
    return parts.map(part => part.text).join('')
}
