import { PiniaColada } from '@pinia/colada'
import { createPinia } from 'pinia'
import { createApp } from 'vue'

import 'geist/css/sans.css'
import 'geist/css/mono.css'
import 'geist/css/pixel.css'
import '@fontsource-variable/newsreader/opsz.css'
import '@fontsource-variable/newsreader/opsz-italic.css'
import './styles/tokens.css'
import './styles/base.css'
import './styles/themes/studio.css'
import './styles/themes/liner-notes.css'
import './styles/themes/instrument-panel.css'

import { configureClient } from './api/client'
import App from './App.vue'
import { router } from './router'

configureClient()
const app = createApp(App)
app.use(createPinia())
app.use(PiniaColada, {})
app.use(router)
app.mount('#app')
