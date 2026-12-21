export type Shortcut =
    | 'close'
    | 'filter'
    | 'import-all'
    | 'import-selected'
    | 'next'
    | 'open'
    | 'previous'
    | 'select-matching'
    | 'select-range'
    | 'toggle-appearance'
    | 'toggle-select'

/** The shortcut of each `KeyboardEvent.key`. */
export const SHORTCUTS: Readonly<Partial<Record<string, Shortcut>>> = {
    '/': 'filter',
    'j': 'next',
    'k': 'previous',
    'x': 'toggle-select',
    'X': 'select-range',
    'Enter': 'open',
    'Escape': 'close',
    'A': 'select-matching',
    'i': 'import-selected',
    'I': 'import-all',
    'D': 'toggle-appearance',
}

const TOGGLES: ReadonlySet<string> = new Set(['checkbox', 'radio'])

/** Returns whether a key typed into `target` is text, which no shortcut takes. */
export function isEditable(target: EventTarget | null): boolean {
    return target instanceof HTMLInputElement
        ? !TOGGLES.has(target.type)
        : target instanceof HTMLTextAreaElement ||
              target instanceof HTMLSelectElement ||
              (target instanceof HTMLElement && target.isContentEditable)
}

// A dialog takes its own keys, such as Escape to dismiss it; the detail's sheet, a
// non-modal dialog beside the table, leaves them to the table.
const DIALOG = '[role=dialog]:not([data-sheet]), [role=alertdialog]'

/** Returns whether `target` is in a dialog, which takes the keys typed in it. */
export function isInDialog(target: EventTarget | null): boolean {
    return target instanceof Element && target.closest(DIALOG) !== null
}

/**
 * Returns the shortcut of a key press, or null for a modified key, a key typed as
 * text, or a key typed in a dialog.
 */
export function shortcutOf(
    event: Pick<KeyboardEvent, 'altKey' | 'ctrlKey' | 'key' | 'metaKey' | 'target'>,
): null | Shortcut {
    return event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        isEditable(event.target) ||
        isInDialog(event.target)
        ? null
        : (SHORTCUTS[event.key] ?? null)
}
