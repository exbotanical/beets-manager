import { describe, expect, it } from 'vitest'

import { fileGroups } from '../../../src/components/release/files'

import type { FolderFileView } from '../../../src/api/generated/types.gen'

function file(path: string, size = 10): FolderFileView {
    return { path, size, kind: 'audio' }
}

describe('fileGroups', () => {
    it.each([
        ['no file', [], []],
        [
            'loose files',
            [file('01.flac'), file('cover.jpg', 5)],
            [['', ['01.flac', 'cover.jpg'], 15]],
        ],
        [
            'discs after the loose files, by name',
            [
                file('CD2/01.flac'),
                file('notes.txt', 1),
                file('CD1/01.flac'),
                file('CD1/02.flac'),
            ],
            [
                ['', ['notes.txt'], 1],
                ['CD1', ['01.flac', '02.flac'], 20],
                ['CD2', ['01.flac'], 10],
            ],
        ],
        [
            'a folder below a disc',
            [file('CD1/scans/back.png', 3)],
            [['CD1', ['scans/back.png'], 3]],
        ],
    ])('groups %s', (_name, files, groups) => {
        expect(
            fileGroups(files).map(group => [
                group.folder,
                group.files.map(entry => entry.name),
                group.bytes,
            ]),
        ).toEqual(groups)
    })
})
