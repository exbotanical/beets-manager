import { describe, expect, it } from 'vitest'

import {
    failedSentence,
    importedSentence,
    skippedSentence,
} from '../../../src/components/run/summary'

describe('importedSentence', () => {
    it.each([
        [0, false, 'Imported no releases.'],
        [1, false, 'Imported 1 release.'],
        [3, false, 'Imported 3 releases.'],
        [3, true, 'Imported 3 releases; the run was stopped.'],
        [0, true, 'Imported no releases; the run was stopped.'],
    ])('counts %i imports, stopped %s, as %j', (imported, interrupted, text) => {
        expect(importedSentence({ imported, interrupted, refused: [], failed: [] })).toBe(
            text,
        )
    })
})

describe('the lines of skipped and failed releases', () => {
    it.each([
        [
            skippedSentence,
            'Drumming: it was not included',
            'Skipped Drumming: it was not included.',
        ],
        [failedSentence, 'In C: disk full', 'Failed to import In C: disk full.'],
        [
            failedSentence,
            'In C: the copy failed.',
            'Failed to import In C: the copy failed.',
        ],
    ])('reads %s', (write, line, text) => {
        expect(write(line)).toBe(text)
    })
})
