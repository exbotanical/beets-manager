/** An event stream that sends nothing, in place of the browser's `EventSource`. */
export class SilentEventSource {
    readonly types: string[] = []
    closed = false

    addEventListener(type: string): void {
        this.types.push(type)
    }

    close(): void {
        this.closed = true
    }
}
