export const productLinks = [
  { to: '/routes', label: '学习路线' },
  { to: '/questions', label: '题库' },
  { to: '/practice', label: '刷题练习' },
  { to: '/interview', label: 'AI 面试' },
]

export const primaryLinks = [{ to: '/home', label: '首页' }, ...productLinks]

export const accountLinks = [
  { to: '/profile', label: '个人中心' },
  { to: '/mistakes', label: '我的错题' },
  { to: '/interview/history', label: '面试记录' },
]

export const footerGroups = [
  { title: '产品', links: productLinks },
  { title: '支持', links: [
    { to: '/help', label: '帮助中心' },
    { to: '/feedback', label: '意见反馈' },
    { to: '/contact', label: '联系我们' },
  ] },
  { title: '关于', links: [
    { to: '/about', label: '关于我们' },
    { to: '/terms', label: '用户协议' },
    { to: '/privacy', label: '隐私政策' },
  ] },
]
