import { createRouter, createWebHistory } from 'vue-router'
import { accountLinks, footerGroups } from './navigation'
import HomeView from './HomeView.vue'
import LoginView from './views/LoginView.vue'
import ModuleView from './ModuleView.vue'

const placeholders = [
  ...footerGroups.flatMap(group => group.links),
  ...accountLinks,
  { to: '/interview/config', label: '面试配置' },
  { to: '/interview/report', label: '面试报告' },
  { to: '/register', label: '学员注册' },
  { to: '/forgot-password', label: '找回密码' },
]

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', component: HomeView, meta: { title: '首页' } },
    { path: '/login', component: LoginView, meta: { standalone: true, title: '学员登录' } },
    ...placeholders.map(({ to, label }) => ({
      path: to, component: ModuleView, meta: { title: label },
    })),
    { path: '/:pathMatch(.*)*', component: ModuleView, meta: { title: '页面不存在', missing: true } },
  ],
  scrollBehavior: (_to, _from, savedPosition) => savedPosition ?? { top: 0 },
})
