/** Gives the text box the widths that a layout would; happy-dom lays out nothing. */
export function widths(element: Element, scrollWidth: number, clientWidth: number): void {
    Object.defineProperty(element, 'scrollWidth', {
        configurable: true,
        value: scrollWidth,
    })
    Object.defineProperty(element, 'clientWidth', {
        configurable: true,
        value: clientWidth,
    })
}

/** Returns the text of each tooltip in the document. */
export function tooltips(): string[] {
    return [...document.body.querySelectorAll('[role=tooltip]')].map(
        tooltip => tooltip.textContent?.trim() ?? '',
    )
}
