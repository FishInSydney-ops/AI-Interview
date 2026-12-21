import { createRouter, createWebHistory } from 'vue-router'
import { accountLinks, footerGroups } from './navigation'
import HomeView from './HomeView.vue'
import LoginView from './views/LoginView.vue'
import { useAccount } from './account'
import ProfileView from './views/ProfileView.vue'
import ResetView from './views/ResetView.vue'
import ModuleView from './ModuleView.vue'

const placeholders = [
  ...footerGroups.flatMap(group => group.links).filter(item => !['/routes', '/questions', '/practice', '/interview'].includes(item.to)),
  ...accountLinks.filter(item => !['/profile', '/mistakes', '/interview/history'].includes(item.to)),
  { to: '/forgot-password', label: '找回密码' },
]

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', alias: '/home', component: HomeView, meta: { title: '首页' } },
    { path: '/login', component: LoginView, meta: { standalone: true, guestOnly: true, title: '学员登录' } },
    { path: '/register', component: LoginView, props: { registering: true }, meta: { standalone: true, guestOnly: true, title: '学员注册' } },
    { path: '/reset-password', component: ResetView, meta: { standalone: true, title: '设置新密码' } },
    { path: '/routes', component: () => import('./views/LearningView.vue'), meta: { title: '学习路线' } },
    { path: '/questions', component: () => import('./views/QuestionsView.vue'), meta: { title: '题库' } },
    { path: '/practice', component: () => import('./views/PracticeView.vue'), meta: { title: '刷题练习' } },
    { path: '/mistakes', component: () => import('./views/MistakesView.vue'), meta: { title: '我的错题' } },
    { path: '/interview', alias: '/interview/config', component: () => import('./views/InterviewConfigView.vue'), meta: { title: 'AI 面试' } },
    { path: '/interview/session/:sessionId', component: () => import('./views/InterviewSessionView.vue'), meta: { standalone: true, title: 'AI 模拟面试' } },
    { path: '/interview/report/:sessionId', component: () => import('./views/InterviewReportView.vue'), meta: { title: '面试报告' } },
    { path: '/interview/history', component: () => import('./views/InterviewHistoryView.vue'), meta: { title: '面试记录' } },
    { path: '/profile', component: ProfileView, meta: { title: '个人中心' } },
    ...placeholders.map(({ to, label }) => ({
      path: to, component: ModuleView, meta: { title: label },
    })),
    { path: '/:pathMatch(.*)*', component: ModuleView, meta: { title: '页面不存在', missing: true } },
  ],
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.path === '/routes' && from.path === to.path) return false
    return { top: 0 }
  },
})

export const profileLogin = { path: '/login', query: { redirect: '/profile' } }

const authRequiredPrefixes = ['/interview/session/', '/interview/report/', '/interview/history']

router.beforeEach(async to => {
  const account = useAccount()
  await account.refresh()
  if (to.path === '/' && !account.student && !account.restricted) return '/login'
  if (account.unavailable) return
  if (account.restricted) {
    if (to.path !== '/reset-password') return '/reset-password'
    return
  }
  if (to.path === '/profile' && !account.student) return profileLogin
  if (authRequiredPrefixes.some(prefix => to.path.startsWith(prefix)) && !account.student) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.meta.guestOnly && account.student) return '/'
  if (to.path === '/reset-password') return '/login'
})
