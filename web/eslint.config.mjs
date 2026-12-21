import { fileURLToPath } from 'node:url'

import { includeIgnoreFile } from '@eslint/compat'
import exbotanical from '@exbotanical/eslint-config'

const gitignore = fileURLToPath(new URL('../.gitignore', import.meta.url))

export default exbotanical(
    { vue: true, typescript: { tsconfigPath: './tsconfig.app.json' } },
    includeIgnoreFile(gitignore),
    { ignores: ['src/api/generated/**'] },
    // Vue escapes interpolated text; v-html would render a release name as markup.
    // A style attribute is inline CSS, which the content security policy refuses.
    { rules: { 'vue/no-v-html': 'error', 'vue/no-static-inline-styles': 'error' } },
    // The API's field names are snake_case, as the Python server names them.
    { rules: { camelcase: ['error', { properties: 'never', ignoreImports: true }] } },
)
