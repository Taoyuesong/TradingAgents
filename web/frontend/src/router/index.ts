import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/run/new' },
    { path: '/run/new', name: 'new-run', component: () => import('@/views/NewRun.vue') },
    { path: '/run/:runId', name: 'live-run', component: () => import('@/views/LiveRun.vue'), props: true },
    { path: '/replay', name: 'replay', component: () => import('@/views/ReplayRun.vue') },
    { path: '/history', name: 'history', component: () => import('@/views/History.vue') },
    { path: '/memory', name: 'memory', component: () => import('@/views/Memory.vue') },
  ],
})

export default router
