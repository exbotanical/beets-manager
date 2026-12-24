/**
 * Copies `text` to the clipboard; returns whether it was copied.
 *
 * The Clipboard API exists only in a secure context, so a page served over plain
 * HTTP at a host name copies through a selected, hidden text area instead.
 */
export async function copyText(text: string): Promise<boolean> {
    if (globalThis.isSecureContext && 'clipboard' in navigator) {
        try {
            await navigator.clipboard.writeText(text)
            return true
        } catch {
            return copySelected(text)
        }
    }
    return copySelected(text)
}

function copySelected(text: string): boolean {
    const area = document.createElement('textarea')
    area.value = text
    area.readOnly = true
    area.className = 'sr-only'
    const focused = document.activeElement
    document.body.append(area)
    area.focus()
    area.select()
    try {
        return document.execCommand('copy')
    } finally {
        area.remove()
        if (focused instanceof HTMLElement) {
            focused.focus()
        }
    }
}
