<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { getHome, type HomeData } from './api'
import HomeStats from './components/HomeStats.vue'
import StudyOverview from './components/StudyOverview.vue'
import PortalIcon from './components/PortalIcon.vue'
import interviewer from './assets/interviewer.svg'
import './styles/home.css'

const shortcuts = [
  { icon: 'dice', title: '随机练习 10 题', text: '快速检验知识掌握度', to: '/practice?mode=random' },
  { icon: 'chat', title: '开始 AI 面试', text: '模拟真实面试场景', to: '/interview/config' },
  { icon: 'play', title: '继续上次学习', text: '从上次中断处继续', to: '/practice?continue=true' },
  { icon: 'map', title: '规划学习路线', text: '找到适合你的方向', to: '/routes' },
] as const

const features = [
  { icon: 'book', title: '题库中心', text: '按学科和阶段浏览题目，回顾解题思路与知识要点。', to: '/questions' },
  { icon: 'chat', title: 'AI 模拟面试', text: '从项目经历说起，在一问一答中练习技术表达。', to: '/interview' },
  { icon: 'pen', title: '刷题练习', text: '用短练习检查理解，回到错题本巩固薄弱知识。', to: '/practice' },
  { icon: 'map', title: '学习路线', text: '按阶段梳理学习顺序，从基础课程逐步走向项目实战。', to: '/routes' },
] as const

const home = ref<HomeData>()
const status = ref<'loading' | 'ready' | 'failed'>('loading')
const controller = new AbortController()
async function loadHome() {
  status.value = 'loading'
  try {
    home.value = await getHome(AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]))
    status.value = 'ready'
  } catch {
    if (!controller.signal.aborted) status.value = 'failed'
  }
}
onMounted(loadHome)
onUnmounted(() => controller.abort())
</script>

<template>
  <div class="home">
    <section class="hero">
      <div class="wrap hero-inner">
        <div class="hero-text">
          <h1>AI 智能面试训练平台</h1>
          <p>从系统学习、刷题巩固到模拟面试，练好每一次回答。</p>
          <div class="hero-actions">
            <RouterLink to="/questions" class="button"><PortalIcon name="book" />浏览题库</RouterLink>
            <RouterLink to="/interview" class="button"><PortalIcon name="chat" />开始 AI 面试</RouterLink>
          </div>
          <HomeStats :data="home" />
          <div v-if="status === 'failed'" class="stats-error" role="alert">
            公开数据暂时无法加载 <button @click="loadHome">重新加载</button>
          </div>
        </div>
        <img class="interviewer" :src="interviewer" width="560" height="410" alt="">
      </div>
    </section>

    <nav class="wrap shortcuts" aria-label="快速开始">
      <RouterLink v-for="item in shortcuts" :key="item.to" :to="item.to">
        <span class="quick-icon"><PortalIcon :name="item.icon" /></span>
        <span><strong>{{ item.title }}</strong><small>{{ item.text }}</small></span>
        <PortalIcon name="next" />
      </RouterLink>
    </nav>

    <section class="wrap home-section" aria-labelledby="features-title">
      <h2 class="section-title" id="features-title">核心功能</h2>
      <div class="features">
        <RouterLink v-for="item in features" :key="item.to" :to="item.to">
          <div class="feature-art"><PortalIcon :name="item.icon" /></div>
          <h3>{{ item.title }}</h3>
          <p>{{ item.text }}</p>
          <PortalIcon name="arrow" />
        </RouterLink>
      </div>
    </section>

    <div class="study-bg"><StudyOverview /></div>

    <section class="wrap home-section" aria-labelledby="stages-title" :aria-busy="status === 'loading'">
      <h2 class="section-title" id="stages-title">{{ home?.question_count ? '热门阶段' : '学习阶段' }}</h2>
      <div v-if="status === 'loading'" class="stage-notice" role="status">正在加载学习阶段…</div>
      <div v-else-if="status === 'failed'" class="stage-notice">
        学习阶段暂时无法加载 <button @click="loadHome">重试</button>
      </div>
      <div v-else-if="!home?.stages.length" class="stage-notice">暂无开放的学习阶段</div>
      <template v-else>
        <p class="section-caption">{{ home.question_count ? '按已上架练习题数量排序' : '按学科浏览，练习题上架后可按阶段选题' }}</p>
        <div class="stages">
          <RouterLink v-for="stage in home.stages" :key="stage.id"
            :to="{ path: '/questions', query: { subject_id: stage.subject_id, stage_id: stage.id } }">
            <span><PortalIcon name="layers" />{{ stage.subject_name }}</span>
            <h3>{{ stage.name }}</h3>
            <small>{{ stage.question_count ? stage.question_count + ' 道练习题' : '暂无上架练习题' }}<PortalIcon name="arrow" /></small>
          </RouterLink>
        </div>
      </template>
    </section>

    <section class="ai-intro">
      <div class="wrap">
        <div class="ai-copy">
          <span>现已上线</span>
          <h2>AI 模拟面试官</h2>
          <p>从一个技术问题开始，练习如何解释思路、举例说明，再面对面试官的追问。</p>
          <ul>
            <li v-for="text in ['智能出题', '实时评分', '面试报告', '知识点回顾']" :key="text">
              <PortalIcon name="check" />{{ text }}
            </li>
          </ul>
          <RouterLink class="button primary" to="/interview">立即体验 AI 面试 <PortalIcon name="arrow" /></RouterLink>
        </div>
        <div class="conversation">
          <h3><PortalIcon name="chat" />AI 面试官 <small>对话示例</small></h3>
          <p>Python 中，列表和元组有什么区别？</p>
          <p>列表可以增删元素，元组创建后不能替换其中的元素。</p>
          <p>如果元组里放了一个列表，能修改这个列表的内容吗？</p>
        </div>
      </div>
    </section>
  </div>
</template>
