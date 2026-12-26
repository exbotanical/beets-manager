import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import OverrideControls from '../../../src/components/release/OverrideControls.vue'
import { component, damaged } from '../../support/views'

import type { ComponentView, Control } from '../../../src/api/generated/types.gen'

function failing(control: Control): ComponentView {
    return component(control === 'incomplete' ? 'completeness' : 'decode', control, {
        outcome: 'fail',
        failure: damaged('01.flac', 1),
        suggestion:
            control === 'justify' ? 'decode: 1 damaged frame on 1 of 2 files' : null,
    })
}

// Each control, and whether it renders a justification input and a switch.
const CONTROLS: [Control, boolean, boolean][] = [
    ['justify', true, true],
    ['incomplete', false, true],
    ['none', false, false],
]

describe('OverrideControls', () => {
    it.each(CONTROLS)(
        'a %s control renders a justification %s and a switch %s',
        (control, input, toggle) => {
            const wrapper = mount(OverrideControls, {
                props: { component: failing(control), busy: false },
            })
            expect([
                wrapper.find('input[type=text]').exists(),
                wrapper.find('[role=switch]').exists(),
            ]).toEqual([input, toggle])
        },
    )

    it('prefills the justification with the suggestion', () => {
        const wrapper = mount(OverrideControls, {
            props: { component: failing('justify'), busy: false },
        })
        expect(wrapper.get<HTMLInputElement>('input[type=text]').element.value).toBe(
            'decode: 1 damaged frame on 1 of 2 files',
        )
    })
})
