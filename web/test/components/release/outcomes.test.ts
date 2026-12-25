import { describe, expect, it } from 'vitest'

import { plainText } from '../../../src/components/common/parts'
import {
    detailParts,
    failureParts,
    reasonLines,
    replacedName,
    trackText,
} from '../../../src/components/release/outcomes'

import type {
    DetailView,
    FailureView,
    ReasonView,
    ReplacementView,
    SourceFailureView,
} from '../../../src/api/generated/types.gen'

const SOURCE_ERROR: SourceFailureView = {
    kind: 'source_error',
    source: 'MusicBrainz',
    message: '503',
}

describe('detailParts', () => {
    it.each<[DetailView, string]>([
        [{ kind: 'not_media' }, 'Neither audio nor artwork'],
        [{ kind: 'content_mismatch', description: 'data' }, 'Content reads as data'],
        [{ kind: 'undecodable' }, 'ffmpeg cannot decode the file'],
        [{ kind: 'damaged_frames', count: 1 }, '1 damaged frame'],
        [{ kind: 'damaged_frames', count: 51 }, '51 damaged frames'],
        [
            { kind: 'tags_after_stream', trailers: ['ID3v1', 'APEv2'] },
            'Tags after the FLAC stream: ID3v1, APEv2',
        ],
        [{ kind: 'flac_test_failed' }, 'flac -t reports an error'],
        [
            { kind: 'lowpass_cutoff', drop_db: 52.9, edge_hz: 16_500 },
            '52 dB drop at 16.5 kHz',
        ],
        [{ kind: 'malware_found', signature: 'Eicar' }, 'Malware found: Eicar'],
    ])('formats %j as %j', (detail, text) => {
        expect(plainText(detailParts(detail))).toBe(text)
    })

    it('puts a file name in code style and a count in tabular figures', () => {
        expect(
            failureParts({
                kind: 'check',
                path: '01.flac',
                detail: { kind: 'damaged_frames', count: 51 },
                others: 0,
            }).map(part => part.kind),
        ).toEqual(['num', 'text', 'text', 'code'])
    })
})

describe('failureParts', () => {
    it.each<[FailureView, string]>([
        [
            {
                kind: 'check',
                path: '01.flac',
                detail: { kind: 'undecodable' },
                others: 1,
            },
            'ffmpeg cannot decode the file in 01.flac, and 1 other file',
        ],
        [{ kind: 'no_candidates' }, 'No candidates'],
        [
            { kind: 'unreadable_files', error: 'bad header' },
            'beets cannot read the files: bad header',
        ],
        [
            { kind: 'source_failed', failure: SOURCE_ERROR },
            'Source unavailable (MusicBrainz: 503)',
        ],
        [
            {
                kind: 'source_failed',
                failure: {
                    kind: 'release_not_found',
                    source: 'Discogs',
                    release_id: 'r1',
                },
            },
            'Source unavailable (Discogs has no release r1)',
        ],
        [
            {
                kind: 'source_failed',
                failure: {
                    kind: 'group_unlisted',
                    source: 'Discogs',
                    group_id: 'm1',
                    error: 'timed out',
                },
            },
            'Source unavailable (Discogs lists no releases of m1: timed out)',
        ],
        [
            {
                kind: 'source_failed',
                failure: { kind: 'no_release_groups', source: 'Manual' },
            },
            'Source unavailable (Manual has no release groups)',
        ],
        [
            {
                kind: 'source_failed',
                failure: {
                    kind: 'release_unread',
                    source: 'Discogs',
                    release_id: 'r1',
                    message: null,
                },
            },
            'Source unavailable (Discogs release r1: not found)',
        ],
        [
            { kind: 'empty_group', source: 'MusicBrainz', group_id: 'g1' },
            'MusicBrainz lists no releases of g1',
        ],
        [
            { kind: 'below_threshold', similarity: 0.5, threshold: 0.75 },
            'Best match 50.0%, below the 75% threshold',
        ],
        [
            {
                kind: 'incomplete',
                missing: [{ disc: 1, number: 3, title: 'Reprise' }],
                tracks: 4,
                unassigned: 0,
            },
            '3 of 4 present',
        ],
        [
            { kind: 'incomplete', missing: [], tracks: 2, unassigned: 1 },
            '2 of 2 present; 1 file matches no track of the release',
        ],
        [
            { kind: 'tracks_unavailable', source: 'MusicBrainz', failure: SOURCE_ERROR },
            'MusicBrainz did not return the tracks (MusicBrainz: 503)',
        ],
        [{ kind: 'in_library' }, 'The folder is in the library folder'],
        [
            { kind: 'many_blocking', albums: ['/lib/A', null] },
            '2 library albums block it; only one can be replaced: /lib/A, an album without files',
        ],
        [
            { kind: 'split_album', album: '/lib/A', relation: 'existing', folders: 2 },
            'The release is already in the library at /lib/A; its files are in 2 folders, so it cannot be replaced',
        ],
        [
            {
                kind: 'outside_library',
                album: '/x/A',
                relation: 'duplicate',
                library: '/lib',
            },
            'beets would skip it as a duplicate of /x/A; its folder is not inside /lib, so it cannot be replaced',
        ],
        [
            { kind: 'split_album', album: null, relation: 'same_name', folders: 0 },
            'An album of the same album artist and title is at an album without files; its files are in 0 folders, so it cannot be replaced',
        ],
    ])('formats %j as %j', (failure, text) => {
        expect(plainText(failureParts(failure))).toBe(text)
    })

    it.each([
        [0.8, 0.75, 'good'],
        [0.5, 0.75, 'bad'],
    ])('tones a similarity of %f against %f as %s', (similarity, threshold, tone) => {
        const parts = failureParts({ kind: 'below_threshold', similarity, threshold })
        expect(parts.find(part => part.kind === 'badge')).toEqual({
            kind: 'badge',
            text: `${(similarity * 100).toFixed(1)}%`,
            tone,
        })
    })
})

describe('reasonLines', () => {
    it.each<[ReasonView, string]>([
        [{ kind: 'too_deep' }, 'It has audio files more than one folder below it'],
        [{ kind: 'no_audio' }, 'It has no audio files'],
        [
            { kind: 'holds_releases' },
            'Its audio files are in folders that are not named as discs',
        ],
        [{ kind: 'inside_release', outer: '/d/a' }, 'It is inside the release /d/a'],
        [{ kind: 'gone' }, 'The folder no longer exists'],
        [{ kind: 'changed_while_checked' }, 'Its files changed while they were checked'],
        [
            { kind: 'damaged_cache', file: '/c/a.json' },
            'Its cache file /c/a.json cannot be read; delete it to plan the release again',
        ],
        [{ kind: 'changed_since_plan' }, 'Its files changed since its plan'],
        [{ kind: 'unreadable' }, 'Its files cannot be read'],
        [
            { kind: 'source_not_searched', source: 'Discogs' },
            'Its release is from Discogs, which the queue does not look up',
        ],
        [
            { kind: 'duplicate_in_run', earlier: '/d/a' },
            'beets would skip it as a duplicate of /d/a',
        ],
        [{ kind: 'declined_incomplete' }, 'It is incomplete'],
        [
            { kind: 'not_replacing', folder: '/lib/A' },
            'It does not replace the library album in /lib/A',
        ],
        [
            { kind: 'no_planned_candidate', release_id: '1469', offered: ['1470'] },
            'beets skipped it: no candidate has the release ID 1469; beets offered 1470',
        ],
        [
            { kind: 'no_planned_candidate', release_id: '1469', offered: [] },
            'beets skipped it: no candidate has the release ID 1469; beets offered none',
        ],
        [
            {
                kind: 'duplicate_in_library',
                albums: [
                    { album_id: 1, artist: 'A', album: 'B', year: 1994 },
                    { album_id: 2, artist: 'A', album: 'B', year: null },
                ],
            },
            'beets skipped it as a duplicate: the library has A - B (1994), album 1; A - B, album 2',
        ],
        [{ kind: 'locked' }, "Another beets-manager import has the library's lock"],
        [{ kind: 'closing' }, 'The server is stopping'],
        [{ kind: 'interrupted' }, 'The server stopped before the import began'],
        [{ kind: 'error', message: 'disk full' }, 'Error: disk full'],
    ])('formats %j as one line, %j', (reason, text) => {
        expect(
            reasonLines(reason).map(line => [line.label, plainText(line.parts)]),
        ).toEqual([[null, text]])
    })

    it('gives each stopping check a line, a blocked one naming its blocker', () => {
        const lines = reasonLines({
            kind: 'not_accepted',
            stoppers: [
                {
                    name: 'decode',
                    label: 'Audio decoding',
                    outcome: 'fail',
                    failure: null,
                    blocked_by: null,
                },
                {
                    name: 'match',
                    label: 'Metadata match',
                    outcome: 'not_run',
                    failure: null,
                    blocked_by: null,
                },
                {
                    name: 'library',
                    label: 'Library conflict',
                    outcome: 'blocked',
                    failure: null,
                    blocked_by: 'match',
                },
                {
                    name: 'completeness',
                    label: 'Track completeness',
                    outcome: 'blocked',
                    failure: null,
                    blocked_by: 'transcode',
                },
            ],
        })
        expect(
            lines.map(line => [line.label, line.outcome, plainText(line.parts)]),
        ).toEqual([
            ['Audio decoding', 'fail', 'Failed'],
            ['Metadata match', 'not_run', 'Did not run'],
            ['Library conflict', 'blocked', 'Blocked by Metadata match'],
            ['Track completeness', 'blocked', 'Blocked by transcode'],
        ])
    })
})

describe('trackText and replacedName', () => {
    it('names a missing track by its disc, number, and title', () => {
        expect(trackText({ disc: 1, number: 3, title: 'Reprise' })).toBe(
            'disc 1, track 3: Reprise',
        )
    })

    const replacing: ReplacementView = {
        album: {
            artist: 'Steve Reich',
            album: 'Drumming',
            year: 1971,
            formats: ['FLAC'],
        },
        folder: '/music/Steve Reich/Drumming',
        moved_to: null,
        kept_in_place: false,
    }

    it.each<[ReplacementView, string]>([
        [replacing, 'Steve Reich - Drumming (1971, FLAC)'],
        [
            { ...replacing, album: { artist: 'A', album: 'B', year: null, formats: [] } },
            'A - B',
        ],
        [{ ...replacing, album: null }, 'the library album'],
    ])('names the replaced album %#', (replacement, name) => {
        expect(replacedName(replacement)).toBe(name)
    })
})
