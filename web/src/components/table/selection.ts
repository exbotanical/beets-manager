/** Returns `selected` with `id` added, or removed when it is there. */
export function toggled(selected: string[], id: string): string[] {
    return selected.includes(id)
        ? selected.filter(other => other !== id)
        : [...selected, id]
}

/**
 * Returns `selected` with each selectable ID from `anchor` to `target` added, in the
 * display order `order`, as a shift-click selects a range.
 */
export function ranged(
    order: string[],
    anchor: string,
    target: string,
    selected: string[],
    selectable: (id: string) => boolean,
): string[] {
    const from = order.indexOf(anchor)
    const to = order.indexOf(target)
    if (from === -1 || to === -1) {
        return toggled(selected, target)
    }
    const range = order
        .slice(Math.min(from, to), Math.max(from, to) + 1)
        .filter(selectable)
    return [...selected, ...range.filter(id => !selected.includes(id))]
}
