import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/', name: 'home', component: () => import('@/views/Home.vue') },
  {
    path: '/chat',
    component: () => import('@/views/ChatLayout.vue'),
    children: [
      { path: '', name: 'chat-index', redirect: '/chat/new' },
      { path: 'new', name: 'chat-new', component: () => import('@/views/ChatDialog.vue') },
      { path: ':id', name: 'chat-detail', component: () => import('@/views/ChatDialog.vue') },
    ],
  },
  { path: '/knowledge', name: 'knowledge', component: () => import('@/views/KnowledgeBase.vue') },
  { path: '/git-repos', name: 'git-repos', component: () => import('@/views/GitRepos.vue') },
  { path: '/history', name: 'history', component: () => import('@/views/History.vue') },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router
