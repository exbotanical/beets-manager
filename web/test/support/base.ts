/** Gives the document a base element at `href`, or none when `href` is null. */
export function setBase(href: null | string): void {
    document.querySelector('base')?.remove()
    if (href !== null) {
        const base = document.createElement('base')
        base.href = href
        document.head.append(base)
    }
}
