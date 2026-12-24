/** Returns `items` with the item at `from` moved to `to`; an index outside leaves them. */
export function moved<T>(items: readonly T[], from: number, to: number): T[] {
    if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) {
        return [...items]
    }
    const next = [...items]
    const [item] = next.splice(from, 1)
    if (item !== undefined) {
        next.splice(to, 0, item)
    }
    return next
}
