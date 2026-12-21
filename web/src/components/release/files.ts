import type { FolderFileView } from '../../api/generated/types.gen'

/** The files of one folder of a release: those directly in it have the folder "". */
export interface FileGroup {
    folder: string
    files: { name: string; file: FolderFileView }[]
    bytes: number
}

/** Returns the files by the folder directly in the release that holds them, loose files first. */
export function fileGroups(files: readonly FolderFileView[]): FileGroup[] {
    const groups = new Map<string, FileGroup>()
    for (const file of files) {
        const slash = file.path.indexOf('/')
        const folder = slash === -1 ? '' : file.path.slice(0, slash)
        const group = groups.get(folder) ?? { folder, files: [], bytes: 0 }
        group.files.push({ name: file.path.slice(slash + 1), file })
        group.bytes += file.size
        groups.set(folder, group)
    }
    return [...groups.values()].sort((a, b) => folderOrder(a.folder, b.folder))
}

// Loose files come first, then the folders by name.
function folderOrder(a: string, b: string): number {
    if (a === '' || b === '') {
        return a === b ? 0 : a === '' ? -1 : 1
    }
    return a.localeCompare(b)
}
