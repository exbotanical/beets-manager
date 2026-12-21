import { createRouter, createWebHistory } from 'vue-router'

import HomeView from './views/HomeView.vue'
import ReviewView from './views/ReviewView.vue'
import SettingsView from './views/SettingsView.vue'

export const router = createRouter({
    history: createWebHistory(),
    routes: [
        { path: '/', component: HomeView },
        { path: '/run/review', component: ReviewView },
        { path: '/settings', component: SettingsView },
    ],
})
