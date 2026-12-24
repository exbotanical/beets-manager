/** Returns the path of the folder of this document's base URL, which ends with a slash. */
export function basePath(): string {
    return new URL('.', document.baseURI).pathname
}
