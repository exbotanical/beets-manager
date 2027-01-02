import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'

import { REFRESH_MS, useRefresh } from '../../../src/lib/theme/useRefresh'

function nothing(): null {
    return null
}

function refreshing(target: EventTarget) {
    let count = 0
    const wrapper = mount(
        defineComponent({
            setup() {
                useRefresh(() => {
                    count += 1
                }, target)
                return nothing
            },
        }),
    )
    return { count: () => count, wrapper }
}

describe('useRefresh', () => {
    beforeEach(() => {
        vi.useFakeTimers()
    })
    afterEach(() => {
        vi.useRealTimers()
    })

    it('refreshes on each focus and each interval, and stops once unmounted', () => {
        const target = new EventTarget()
        const { count, wrapper } = refreshing(target)
        target.dispatchEvent(new Event('focus'))
        vi.advanceTimersByTime(REFRESH_MS * 2)
        const before = count()
        wrapper.unmount()
        target.dispatchEvent(new Event('focus'))
        vi.advanceTimersByTime(REFRESH_MS)
        expect([before, count()]).toEqual([3, 3])
    })
})
