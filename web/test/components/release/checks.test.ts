import { describe, expect, it } from 'vitest'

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
    detail: '3 damaged frames',
}

const PLAN = [
    component('malware', 'none'),
    component('content', 'none', { findings: [WARNING] }),
    component('decode', 'justify', { outcome: 'fail', detail: '01.flac: 51 frames' }),
    component('flac', 'justify', {
        outcome: 'fail',
        detail: '02.flac: bad CRC',
        overridden: true,
    }),
    component('match', 'none', { outcome: 'blocked', detail: 'decode' }),
    component('library', 'none', { outcome: 'not_run' }),
    component('type', 'none'),
]

function rows(groups: ReturnType<typeof checkGroups>, group: 'attention' | 'passed') {
    return groups[group].map(row => [row.component.name, row.status, row.detail])
}

describe('checkGroups', () => {
    it('lists failures, overrides, warnings, blocked, and not run, then the passes', () => {
        const groups = checkGroups(PLAN)
        expect([rows(groups, 'attention'), rows(groups, 'passed')]).toEqual([
            [
                ['decode', 'fail', '01.flac: 51 frames'],
                ['flac', 'overridden', '02.flac: bad CRC'],
                ['content', 'warn', '01.flac: 3 damaged frames'],
                ['match', 'blocked', 'decode did not pass'],
                ['library', 'not_run', 'no result fits the release as it is now'],
            ],
            [
                ['malware', 'pass', ''],
                ['type', 'pass', ''],
            ],
        ])
    })

    it.each([
        ['one warning', [WARNING], '01.flac: 3 damaged frames'],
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
            'The check failed: 01.flac: 51 frames. An override accepts it.',
            'The check failed: 02.flac: bad CRC. The override accepts it.',
            'The check passed with warnings: 01.flac: 3 damaged frames.',
            'The check did not run, because decode did not pass.',
            'The check has no result that fits the release as it is now.',
            'The check passed.',
            'The check passed.',
        ])
    })

    it('says that no override accepts a failure that takes none', () => {
        const [row] = checkGroups([
            component('malware', 'none', { outcome: 'fail', detail: 'Eicar' }),
        ]).attention
        expect(row ? statusDescription(row) : null).toBe(
            'The check failed: Eicar. No override accepts it.',
        )
    })
})
