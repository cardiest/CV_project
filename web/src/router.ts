import { createRouter, createWebHistory } from 'vue-router'
import CaptureView from './capture/CaptureView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: CaptureView },
    { path: '/library', component: () => import('./jobs/LibraryView.vue') },
    import.meta.env.HAS_CLASSROOM
      ? { path: '/jobs/classroom/view', component: () => import('./viewer/DemoView.vue') }
      : { path: '/jobs/classroom/view', redirect: '/' },
    { path: '/jobs/:id([a-zA-Z0-9_-]+)/:view(view)?', component: () => import('./jobs/JobView.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})
