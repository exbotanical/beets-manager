import { useQuery } from '@pinia/colada'

import { getAppearance } from '../api/generated/sdk.gen'

/** The theme and appearance that config.toml sets. */
export function useAppearance() {
    return useQuery({
        key: ['appearance'],
        query: async () => (await getAppearance({ throwOnError: true })).data,
    })
}
