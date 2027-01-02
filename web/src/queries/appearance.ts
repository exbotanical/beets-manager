import { useQuery } from '@pinia/colada'

import { getAppearance, getThemeCss } from '../api/generated/sdk.gen'

import type { AppearanceView } from '../api/generated/types.gen'

/** The appearance, and the entity tag of the applied theme's stylesheet. */
export interface Appearance {
    view: AppearanceView
    sheetTag: null | string
}

/** The applied theme, the mode, and the themes of the selection and the config. */
export function useAppearance() {
    return useQuery({
        key: ['appearance'],
        query: async (): Promise<Appearance> => {
            const [view, sheet] = await Promise.all([
                getAppearance({ throwOnError: true }),
                getThemeCss({ throwOnError: true, parseAs: 'text' }),
            ])
            return { view: view.data, sheetTag: sheet.response.headers.get('etag') }
        },
    })
}
