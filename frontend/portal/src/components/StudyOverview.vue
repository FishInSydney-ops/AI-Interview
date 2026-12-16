<script setup lang="ts">
import PortalIcon from './PortalIcon.vue'
import { accountLinks } from '../navigation'
</script>

<template>
  <section class="study wrap" aria-labelledby="study-title">
    <div class="study-intro">
      <h2 id="study-title">继续学习</h2>
      <p>学员账号开放后，可在这里查看近 7 天的练习记录。</p>
      <RouterLink to="/routes" class="button primary">浏览学习路线 <PortalIcon name="arrow" /></RouterLink>
    </div>
    <div class="study-detail">
      <div class="study-head">
        <h3><PortalIcon name="chart" />学习统计</h3>
        <nav aria-label="个人学习"><RouterLink v-for="item in accountLinks" :key="item.to" :to="item.to">{{ item.label }}</RouterLink></nav>
      </div>
      <dl>
        <div v-for="label in ['连续学习天数', '正确率', '总练习数', '今日已刷']" :key="label">
          <dt>{{ label }}</dt><dd aria-label="登录后查看">—</dd>
        </div>
      </dl>
    </div>
  </section>
</template>

<style scoped>
.study { display: grid; grid-template-columns: 1fr 1.5fr; gap: 32px; align-items: center; padding-block: 54px; }
.study-intro p { color: var(--muted); margin: 12px 0 22px; }
.study-detail { background: white; border-radius: 20px; padding: 26px 32px; box-shadow: 0 6px 35px #3c38620a; border: 1px solid var(--line); }
.study-head, h3, nav, dl { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; }
.study-head, dl { justify-content: space-between; }
h2, h3 { margin: 0; }
h2 { font-size: 28px; }
h3 { font-size: 18px; gap: 9px; }
h3 svg { color: var(--accent); }
nav { color: var(--accent); font-size: 14px; }
nav a:hover { text-decoration: underline; }
dl { border-top: 1px solid var(--line); padding-top: 20px; margin: 22px 0 0; }
dl div { display: flex; flex-direction: column-reverse; }
dt { font-size: 14px; color: var(--muted); }
dd { font-size: 22px; margin: 0 0 6px; }
@media(max-width: 850px) {
  .study { grid-template-columns: 1fr; gap: 22px; padding-block: 36px; }
  .study-detail { padding: 20px; }
  dt { font-size: 12px; }
  dl { gap: 8px; }
}
@media(max-width: 380px) { dl div { flex-basis: 46%; } }
</style>
