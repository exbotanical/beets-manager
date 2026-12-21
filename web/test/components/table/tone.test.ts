import { describe, expect, it } from 'vitest'

import { tableRows } from '../../../src/components/table/rows'
import { rowTone } from '../../../src/components/table/tone'
import { folderRow, readyRelease, runView } from '../../support/views'

import type { ReleaseStage } from '../../../src/api/events'
import type { FolderState, Section } from '../../../src/api/generated/types.gen'
import type { Tone } from '../../../src/components/table/tone'

function toneOf(
    state: FolderState,
    section: null | Section,
    stage: null | ReleaseStage,
): Tone {
    const run =
        section === null ? null : runView({ releases: [readyRelease('a', { section })] })
    const progress = stage === null ? [] : [{ id: 'a', stage, done: 0, total: 0 }]
    const [row] = tableRows([folderRow('a', { state })], run, progress)
    if (!row) {
        throw new Error('a row was expected')
    }
    return rowTone(row)
}

describe('rowTone', () => {
    it.each<[FolderState, null | Section, null | ReleaseStage, Tone]>([
        ['accepted', null, null, 'ok'],
        ['stale', null, null, 'warn'],
        ['pending', 'planning', null, 'idle'],
        ['pending', 'planning', 'hashing', 'active'],
        ['pending', 'planning', 'planned', 'active'],
        ['pending', 'failed', 'planned', 'danger'],
        ['pending', 'ready', 'importing', 'active'],
        ['pending', 'ready', 'error', 'danger'],
        ['pending', 'unidentified', null, 'warn'],
    ])('a %s folder, %s, at %s is %s', (state, section, stage, tone) => {
        expect(toneOf(state, section, stage)).toBe(tone)
    })
})
