import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import CheckList from '../../../src/components/release/CheckList.vue'
import { component } from '../../support/views'

const COMPONENTS = [
    component('malware', 'none'),
    component('decode', 'justify', {
        outcome: 'fail',
        failure: {
            kind: 'check',
            path: '01.flac',
            detail: { kind: 'damaged_frames', count: 51 },
            others: 0,
        },
        findings: [
            {
                severity: 'failure',
                path: '01.flac',
                detail: { kind: 'damaged_frames', count: 51 },
            },
        ],
        suggestion: 'decode: 51 damaged frames on 1 of 2 files',
    }),
    component('type', 'none'),
    component('completeness', 'incomplete', {
        outcome: 'fail',
        failure: {
            kind: 'incomplete',
            missing: [{ disc: 1, number: 3, title: 'Reprise' }],
            tracks: 4,
            unassigned: 0,
        },
    }),
    component('match', 'none', {
        outcome: 'fail',
        failure: { kind: 'below_threshold', similarity: 0.5, threshold: 0.75 },
    }),
]

function list(editable: boolean) {
    return mount(CheckList, { props: { components: COMPONENTS, editable } })
}

function checks(wrapper: ReturnType<typeof list>): (string | undefined)[] {
    return wrapper.findAll('li.check').map(item => item.attributes('data-check'))
}

describe('CheckList', () => {
    it('shows the failing check and folds the passes into one row', async () => {
        const wrapper = list(false)
        const folded = checks(wrapper)
        await wrapper.get('[data-test=passed-checks]').trigger('click')
        expect([folded, checks(wrapper)]).toEqual([
            ['decode', 'completeness', 'match'],
            ['decode', 'completeness', 'match', 'malware', 'type'],
        ])
    })

    it('names each check by its label, with its identifier beside it', async () => {
        const wrapper = list(false)
        await wrapper.get('[data-test=passed-checks]').trigger('click')
        expect(
            wrapper
                .findAll('li.check')
                .map(item => [
                    item.get('.check-label').text(),
                    item.get('.check-id').text(),
                ]),
        ).toEqual([
            ['Label of decode', 'decode'],
            ['Label of completeness', 'completeness'],
            ['Label of match', 'match'],
            ['Label of malware', 'malware'],
            ['Label of type', 'type'],
        ])
    })

    it('shows each finding of an expanded row as its file, severity, and message', async () => {
        const wrapper = list(false)
        const hidden = wrapper.find('.finding').exists()
        await wrapper.get('[data-test=findings-decode]').trigger('click')
        const finding = wrapper.get('.finding')
        expect([
            hidden,
            finding.get('.finding-path').text(),
            finding.get('.finding-severity').text(),
            finding.get('.finding-detail').text(),
        ]).toEqual([false, '01.flac', 'fail', '51 damaged frames'])
    })

    it('formats a failing check with its file in code style', () => {
        const detail = list(false).get('[data-check=decode] [data-test=check-detail]')
        expect([detail.text(), detail.get('code').text()]).toEqual([
            '51 damaged frames in 01.flac',
            '01.flac',
        ])
    })

    it('lists the missing tracks of an incomplete release, and how many are present', () => {
        const row = list(false).get('[data-check=completeness]')
        expect([
            row.get('[data-test=check-detail]').text(),
            row.findAll('[data-test=missing-tracks] li').map(item => item.text()),
        ]).toEqual(['3 of 4 present', ['disc 1, track 3: Reprise']])
    })

    it('reads a failed match by its similarity, in a badge, and its threshold', () => {
        const detail = list(false).get('[data-check=match] [data-test=check-detail]')
        const badge = detail.get('[data-test=badge]')
        expect([detail.text(), badge.text(), badge.attributes('data-tone')]).toEqual([
            'Best match 50.0%, below the 75% threshold',
            '50.0%',
            'danger',
        ])
    })

    it.each([
        [true, 1],
        [false, 0],
    ])('editable %s renders %i override switch on the failing row', (editable, count) => {
        const row = list(editable).get('[data-check=decode]')
        expect(row.findAll('[role=switch]')).toHaveLength(count)
    })

    it('names the check of an override', async () => {
        const wrapper = list(true)
        await wrapper.get('[data-check=decode] [role=switch]').trigger('click')
        expect(wrapper.emitted('override')).toEqual([
            ['decode', true, 'decode: 51 damaged frames on 1 of 2 files'],
        ])
    })

    it('asks to re-run one check from its row, or every check from the list', async () => {
        const wrapper = list(true)
        await wrapper.get('[data-test=rerun-decode]').trigger('click')
        await wrapper.get('[data-test=passed-checks]').trigger('click')
        await wrapper.get('[data-test=rerun-malware]').trigger('click')
        await wrapper.get('[data-test=rerun-all]').trigger('click')
        expect([
            wrapper.get('[data-test=rerun-decode]').attributes('aria-label'),
            wrapper.emitted('rerun'),
        ]).toEqual([
            `Re-run ${COMPONENTS[1]?.label ?? ''}`,
            [[['decode']], [['malware']], [[]]],
        ])
    })

    it('offers no re-run outside the review', () => {
        expect(list(false).find('[data-test^=rerun]').exists()).toBe(false)
    })
})
