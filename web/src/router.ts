import { createRouter, createWebHistory } from 'vue-router'
import CaptureView from './capture/CaptureView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: CaptureView },
    { path: '/library', component: () => import('./jobs/LibraryView.vue') },
    { path: '/jobs/classroom/view', component: () => import('./viewer/DemoView.vue'),
      beforeEnter: () => import.meta.env.HAS_CLASSROOM ? true : '/' },
    { path: '/jobs/:id([a-zA-Z0-9_-]+)/:view(view)?', component: () => import('./jobs/JobView.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})
