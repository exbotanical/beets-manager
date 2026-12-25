import { describe, expect, it } from 'vitest'

import { plainText } from '../../../src/components/common/parts'
import {
    checkGroups,
    statusCounts,
    statusDescription,
} from '../../../src/components/release/checks'
import { component } from '../../support/views'

import type { FindingView } from '../../../src/api/generated/types.gen'

const WARNING: FindingView = {
    severity: 'warning',
    path: '01.flac',
    detail: { kind: 'damaged_frames', count: 3 },
}

const PLAN = [
    component('malware', 'none'),
    component('content', 'none', { findings: [WARNING] }),
    component('decode', 'justify', {
        outcome: 'fail',
        failure: {
            kind: 'check',
            path: '01.flac',
            detail: { kind: 'damaged_frames', count: 51 },
            others: 0,
        },
    }),
    component('flac', 'justify', {
        outcome: 'fail',
        failure: {
            kind: 'check',
            path: '02.flac',
            detail: { kind: 'flac_test_failed' },
            others: 2,
        },
        overridden: true,
    }),
    component('match', 'none', { outcome: 'blocked', blocked_by: 'decode' }),
    component('library', 'none', { outcome: 'not_run' }),
    component('type', 'none'),
]

function rows(groups: ReturnType<typeof checkGroups>, group: 'attention' | 'passed') {
    return groups[group].map(row => [
        row.component.name,
        row.status,
        plainText(row.detail),
    ])
}

describe('checkGroups', () => {
    it('lists failures, overrides, warnings, blocked, and not run, then the passes', () => {
        const groups = checkGroups(PLAN)
        expect([rows(groups, 'attention'), rows(groups, 'passed')]).toEqual([
            [
                ['decode', 'fail', '51 damaged frames in 01.flac'],
                [
                    'flac',
                    'overridden',
                    'flac -t reports an error in 02.flac, and 2 other files',
                ],
                ['content', 'warn', '3 damaged frames in 01.flac'],
                ['match', 'blocked', 'Label of decode did not pass'],
                ['library', 'not_run', 'no result fits the release as it is now'],
            ],
            [
                ['malware', 'pass', ''],
                ['type', 'pass', ''],
            ],
        ])
    })

    it.each([
        ['one warning', [WARNING], '3 damaged frames in 01.flac'],
        ['two warnings', [WARNING, { ...WARNING, path: '02.flac' }], '2 warnings'],
    ])('details a pass with %s', (_name, findings, detail) => {
        const groups = checkGroups([component('decode', 'none', { findings })])
        expect(rows(groups, 'attention')).toEqual([['decode', 'warn', detail]])
    })

    it('reads a pass with an info finding as a pass', () => {
        const info: FindingView = { ...WARNING, severity: 'info' }
        const groups = checkGroups([component('decode', 'none', { findings: [info] })])
        expect(rows(groups, 'passed')).toEqual([['decode', 'pass', '']])
    })

    it('counts each status in list order', () => {
        expect(statusCounts(checkGroups(PLAN))).toEqual([
            ['fail', 1],
            ['overridden', 1],
            ['warn', 1],
            ['blocked', 1],
            ['not_run', 1],
            ['pass', 2],
        ])
    })

    it('has no rows without components', () => {
        expect(checkGroups([])).toEqual({ attention: [], passed: [] })
    })
})

describe('statusDescription', () => {
    it('explains each status of the plan', () => {
        const groups = checkGroups(PLAN)
        expect(
            [...groups.attention, ...groups.passed].map(row => statusDescription(row)),
        ).toEqual([
            'The check failed: 51 damaged frames in 01.flac. An override accepts it.',
            'The check failed: flac -t reports an error in 02.flac, and 2 other files. The override accepts it.',
            'The check passed with warnings: 3 damaged frames in 01.flac.',
            'The check did not run, because Label of decode did not pass.',
            'The check has no result that fits the release as it is now.',
            'The check passed.',
            'The check passed.',
        ])
    })

    it('says that no override accepts a failure that takes none', () => {
        const [row] = checkGroups([
            component('malware', 'none', {
                outcome: 'fail',
                failure: {
                    kind: 'check',
                    path: 'setup.exe',
                    detail: { kind: 'malware_found', signature: 'Eicar' },
                    others: 0,
                },
            }),
        ]).attention
        expect(row ? statusDescription(row) : null).toBe(
            'The check failed: Malware found: Eicar in setup.exe. No override accepts it.',
        )
    })
})
