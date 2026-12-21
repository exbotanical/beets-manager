import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import PathSegments from '../../../src/components/common/PathSegments.vue'
import { pending, resolved } from '../../support/views'

describe('PathSegments', () => {
    it('shows a resolved segment as text and a pending one as its template', () => {
        const segments = [
            resolved('Steve Reich'),
            pending('$album%aunique{}', 'album', 'aunique'),
        ]
        const wrapper = mount(PathSegments, { props: { segments } })
        const waiting = wrapper.findAll('[data-test=segment-pending]')
        expect([
            wrapper.findAll('[data-test=segment]').map(segment => segment.text()),
            waiting.map(segment => [segment.text(), segment.attributes('title')]),
        ]).toEqual([
            ['Steve Reich'],
            [['$album%aunique{}', 'waiting for album, aunique']],
        ])
    })

    it('shows markup in a segment as text', () => {
        const segments = [resolved('<img src=x onerror=alert(1)>'), resolved('Drumming')]
        const wrapper = mount(PathSegments, { props: { segments } })
        expect([wrapper.find('img').exists(), wrapper.text()]).toEqual([
            false,
            '<img src=x onerror=alert(1)>/Drumming',
        ])
    })
})
