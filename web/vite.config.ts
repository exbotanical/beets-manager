import { fileURLToPath, URL } from 'node:url'

import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

// The API of dev mode, which `python -m tests.interfaces.web.dev` serves on the fixture data.
const api = 'http://127.0.0.1:8339'

export default defineConfig({
    // The built pages load their assets relative to the page's base element, which
    // the server sets to the path that a proxy serves the app below.
    base: './',
    plugins: [vue()],
    build: {
        outDir: fileURLToPath(
            new URL('../src/beets_manager/interfaces/web/static', import.meta.url),
        ),
        emptyOutDir: true,
    },
    server: {
        // The dev API admits the pages of this host and port only.
        host: '127.0.0.1',
        port: 5173,
        strictPort: true,
        proxy: {
            '/api': { target: api },
        },
    },
    test: {
        environment: 'happy-dom',
        include: ['test/**/*.test.ts'],
        // The contrast test reads the token and theme stylesheets, which Vitest
        // otherwise empties.
        css: { include: [/\/styles\/(?:tokens|base|themes\/[\w-]+)\.css/] },
    },
})
