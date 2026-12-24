import { createRouter, createWebHistory } from 'vue-router'

import { basePath } from './api/base'
import HomeView from './views/HomeView.vue'
import ReviewView from './views/ReviewView.vue'
import SettingsView from './views/SettingsView.vue'

export const router = createRouter({
    history: createWebHistory(basePath()),
    routes: [
        { path: '/', component: HomeView },
        { path: '/review', component: ReviewView },
        { path: '/settings', component: SettingsView },
    ],
})
