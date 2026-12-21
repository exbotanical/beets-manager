import { useQuery } from '@pinia/colada'

import { getFolder, getFolders } from '../api/generated/sdk.gen'

/** The rows of the home view, from the cached plans; nothing refetches them on a timer. */
export function useFolders() {
    return useQuery({
        key: ['folders'],
        query: async () => (await getFolders({ throwOnError: true })).data,
    })
}

/** The files and the cached plan of the folder `id()` of web.folder. */
export function useFolderDetail(id: () => string) {
    return useQuery({
        key: () => ['folders', id()],
        query: async () =>
            (await getFolder({ path: { folder: id() }, throwOnError: true })).data,
    })
}
